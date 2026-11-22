import { createContext, use, useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import {
  RuntimeHttpError,
  runtimeAttachment,
  runtimeAttachmentPreview,
  runtimeDeleteAttachment,
  runtimeUploadAttachment,
} from '../../../lib/runtimeApi'
import {
  admit,
  imageRoutes,
  newKey,
  reduce,
  routeKey,
  sendState,
  uploadRetryable,
  type AttachmentReceipt,
  type Chip,
  type EgressRoute,
} from './model'

/* RUNTIME-CHAT-003D: files live only in memory for a retry; nothing here persists bytes, base64 or paths. */

const CONSENT_KEY = 'sai.visionConsent.v1'

function loadApprovals(): Set<string> {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(CONSENT_KEY) || '[]')
    return new Set(Array.isArray(parsed) ? (parsed as string[]) : [])
  } catch {
    return new Set()
  }
}

function saveApprovals(keys: Set<string>) {
  try {
    localStorage.setItem(CONSENT_KEY, JSON.stringify([...keys]))
  } catch {
  }
}

export type DeliveryState =
  | null
  | { kind: 'failed'; code: string | null }
  | { kind: 'unknown' }
  | { kind: 'checking' }
  | { kind: 'not_delivered' }
  /** RUNTIME-DURABILITY-001: the runtime has the message but no answer yet. */
  | { kind: 'unanswered' }

export type AttachmentsApi = {
  chips: Chip[]
  previews: Record<string, string>
  announcement: string
  busy: boolean
  ids: string[]
  addFiles: (files: File[]) => void
  retry: (key: string) => void
  remove: (key: string) => void
  /** 'gone' only when the runtime answered that the handle is gone; a dropped connection is 'retry'. */
  reattach: (summary: { attachment_id: string; display_name?: string; kind?: string; size?: number }) => Promise<'ok' | 'gone' | 'retry'>
  markSent: () => void
  /** Image-egress approval for the routes the current uploads would use. */
  routes: EgressRoute[]
  answerRoute: AttachmentReceipt['answer_route'] | null
  approved: boolean
  approvalChanged: boolean
  setApproved: (on: boolean) => void
  consentPayload: () => EgressRoute[] | undefined
  delivery: DeliveryState
  setDelivery: (d: DeliveryState) => void
  onReconcile?: () => void
  onResend?: () => void
}

const Ctx = createContext<AttachmentsApi | null>(null)
export const AttachmentsProvider = Ctx.Provider
export const useAttachments = () => use(Ctx)

export function useAttachmentsState(opts: {
  onFirstAttach?: () => void
  onReconcile?: () => void
  onResend?: () => void
  announce: (key: string, vars?: Record<string, unknown>) => string
}): AttachmentsApi {
  const [chips, dispatch] = useReducer(reduce, [] as Chip[])
  const [previews, setPreviews] = useState<Record<string, string>>({})
  const [announcement, setAnnouncement] = useState('')
  const [approvals, setApprovals] = useState<Set<string>>(() => loadApprovals())
  const [delivery, setDelivery] = useState<DeliveryState>(null)
  const files = useRef(new Map<string, File>())
  const aborts = useRef(new Map<string, AbortController>())
  const previewsRef = useRef(previews)
  const chipsRef = useRef(chips)
  useEffect(() => {
    previewsRef.current = previews
    chipsRef.current = chips
  }, [previews, chips])
  const { announce, onFirstAttach } = opts

  const upload = useCallback(
    (key: string, file: File) => {
      const ctl = new AbortController()
      aborts.current.set(key, ctl)
      runtimeUploadAttachment(file, file.name, ctl.signal)
        .then((receipt) => {
          dispatch({ type: 'uploaded', key, receipt })
          setAnnouncement(announce('attachments.announce.uploaded', { name: receipt.display_name }))
          if (receipt.kind === 'png' || receipt.kind === 'jpeg' || receipt.kind === 'webp') {
            runtimeAttachmentPreview(receipt.attachment_id, ctl.signal)
              .then((blob) => {
                const url = URL.createObjectURL(blob)
                setPreviews((p) => ({ ...p, [key]: url }))
              })
              .catch(() => undefined)
          }
        })
        .catch((err: unknown) => {
          if ((err as Error)?.name === 'AbortError') return
          const code = err instanceof RuntimeHttpError ? err.code || `http_${err.status}` : 'network'
          dispatch({ type: 'failed', key, error: code, retryable: uploadRetryable(err) })
          setAnnouncement(announce('attachments.announce.failed', { name: file.name }))
        })
    },
    [announce],
  )

  const addFiles = useCallback(
    (list: File[]) => {
      if (!list.length) return
      const snapshot = chipsRef.current
      const admitted = admit(snapshot, list.map((f) => ({ name: f.name, size: f.size, type: f.type })))
      dispatch({ type: 'added', chips: admitted })
      chipsRef.current = [...snapshot, ...admitted]
      admitted.forEach((chip, i) => {
        if (chip.status === 'uploading') {
          files.current.set(chip.key, list[i])
          upload(chip.key, list[i])
        }
      })
      if (!snapshot.length) onFirstAttach?.()
      const rejected = admitted.filter((c) => c.status === 'rejected').length
      setAnnouncement(announce('attachments.announce.added', { count: admitted.length - rejected, rejected }))
    },
    [upload, onFirstAttach, announce],
  )
  const dropPreview = (key: string) => {
    const url = previewsRef.current[key]
    if (url) URL.revokeObjectURL(url)
    setPreviews((p) => {
      const next = { ...p }
      delete next[key]
      return next
    })
  }

  const retry = useCallback(
    (key: string) => {
      const file = files.current.get(key)
      if (!file) return
      dispatch({ type: 'retry', key })
      upload(key, file)
    },
    [upload],
  )

  const remove = useCallback((key: string) => {
    const chip = chipsRef.current.find((c) => c.key === key)
    if (!chip) return
    aborts.current.get(key)?.abort()
    aborts.current.delete(key)
    files.current.delete(key)
    dropPreview(key)
    // RUNTIME-CHAT-003A lifecycle: only a never-sent upload is deleted; a handle
    // re-attached from an earlier message stays, referenced by that message.
    if (chip.status === 'uploaded' && chip.receipt?.state === 'UPLOADED') {
      dispatch({ type: 'removing', key })
      const id = chip.receipt.attachment_id
      void (async () => {
        for (let i = 0; i < 3; i++) {
          try {
            const fresh = await runtimeAttachment(id)
            if (fresh.state === 'UPLOADED') await runtimeDeleteAttachment(id)
            break
          } catch (err) {
            if (err instanceof RuntimeHttpError) break
            await new Promise((r) => setTimeout(r, 400 * (i + 1)))
          }
        }
        dispatch({ type: 'removed', key })
      })()
    } else {
      dispatch({ type: 'removed', key })
    }
    setAnnouncement(announce('attachments.announce.removed', { name: chip.name }))
  }, [announce])

  const reattach = useCallback(
    async (summary: { attachment_id: string; display_name?: string; kind?: string; size?: number }) => {
      let dropped = false
      for (let i = 0; i < 3; i++) {
        dropped = false
        try {
          const receipt = await runtimeAttachment(summary.attachment_id)
          if (receipt.state === 'REMOVED' || receipt.state === 'EXPIRED') break
          const family = receipt.kind === 'pdf' ? 'pdf' : receipt.kind === 'txt' || receipt.kind === 'md' ? 'text' : 'image'
          const chip: Chip = { key: newKey(), name: receipt.display_name, size: receipt.size, family, status: 'uploaded', receipt }
          dispatch({ type: 'restored', chip })
          setAnnouncement(announce('attachments.announce.reattached', { name: receipt.display_name }))
          return 'ok'
        } catch (err) {
          if (err instanceof RuntimeHttpError) break
          dropped = true
          await new Promise((r) => setTimeout(r, 400 * (i + 1)))
        }
      }
      if (dropped) {
        setAnnouncement(announce('attachments.announce.reattachFailed', { name: summary.display_name ?? '' }))
        return 'retry'
      }
      setAnnouncement(announce('attachments.announce.expired', { name: summary.display_name ?? '' }))
      return 'gone'
    },
    [announce],
  )

  const markSent = useCallback(() => {
    for (const c of chipsRef.current) {
      if (c.status === 'uploaded') {
        files.current.delete(c.key)
        dropPreview(c.key)
      }
    }
    dispatch({ type: 'sent' })
  }, [])

  useEffect(
    () => () => {
      Object.values(previewsRef.current).forEach((u) => URL.revokeObjectURL(u))
      aborts.current.forEach((c) => c.abort())
    },
    [],
  )

  const routes = useMemo(() => imageRoutes(chips), [chips])
  const answerRoute = useMemo(
    () => chips.find((c) => c.status === 'uploaded' && c.receipt?.answer_route)?.receipt?.answer_route ?? null,
    [chips],
  )
  const approved = routes.length > 0 && routes.every((r) => approvals.has(routeKey(r)))
  const approvalChanged = !approved && routes.length > 0 && approvals.size > 0 &&
    routes.some((r) => [...approvals].some((k) => k.startsWith(`${r.provider}|`)))

  const setApproved = useCallback(
    (on: boolean) => {
      setApprovals((prev) => {
        const next = new Set(prev)
        for (const r of routes) {
          if (on) next.add(routeKey(r))
          else next.delete(routeKey(r))
        }
        saveApprovals(next)
        return next
      })
    },
    [routes],
  )

  const { ids, busy } = useMemo(() => sendState(chips), [chips])
  const consentPayload = useCallback(() => (approved ? routes : undefined), [approved, routes])
  const { onReconcile, onResend } = opts
  return useMemo(() => ({
    chips,
    previews,
    announcement,
    busy,
    ids,
    addFiles,
    retry,
    remove,
    reattach,
    markSent,
    routes,
    answerRoute,
    approved,
    approvalChanged,
    setApproved,
    consentPayload,
    delivery,
    setDelivery,
    onReconcile,
    onResend,
  }), [chips, previews, announcement, busy, ids, addFiles, retry, remove, reattach, markSent, routes, answerRoute, approved,
    approvalChanged, setApproved, consentPayload, delivery, onReconcile, onResend])
}
