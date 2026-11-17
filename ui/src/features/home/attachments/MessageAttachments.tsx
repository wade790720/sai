import { FileText, Image as ImageIcon } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from '../../../components/Link'
import type { AttachmentRead } from '../../../lib/runtimeApi'
import { useAttachments } from './useAttachments'
import './attachments.css'

/**
 * What a sent message carried, and what the turn did with it (RUNTIME-CHAT-003D).
 * Only summaries (name, kind, size) — never bytes, previews or paths — so they
 * survive reload from the thread's metadata. Re-attaching is an explicit act:
 * the runtime re-checks the handle's scope and expiry before it returns.
 */

export type SentAttachment = { attachment_id: string; display_name: string; kind: string; size?: number }

const isImage = (kind: string) => kind === 'png' || kind === 'jpeg' || kind === 'webp'

export function SentAttachments({ items }: { items: SentAttachment[] }) {
  const { t } = useTranslation('home')
  const att = useAttachments()
  const [gone, setGone] = useState<Record<string, boolean>>({})
  return (
    <ul className="sai-msg-att" aria-label={t('attachments.sentLabel', { count: items.length })}>
      {items.map((a) => {
        const Icon = isImage(a.kind) ? ImageIcon : FileText
        return (
          <li key={a.attachment_id} className="sai-msg-att__item">
            <Icon size={12} strokeWidth={1.8} aria-hidden />
            <span title={a.display_name}>{a.display_name}</span>
            {att && !gone[a.attachment_id] && (
              <Link
                aria-label={t('attachments.reattachLabel', { name: a.display_name })}
                onClick={async () => {
                  // Only the runtime saying "gone" hides the action; a dropped connection keeps it.
                  if ((await att.reattach(a)) === 'gone') setGone((g) => ({ ...g, [a.attachment_id]: true }))
                }}>
                {t('attachments.reattach')}
              </Link>
            )}
            {gone[a.attachment_id] && <span className="sai-att__muted">{t('attachments.expired')}</span>}
          </li>
        )
      })}
    </ul>
  )
}

/** One line per attachment, stated by the runtime: read, partly shown, or not read and why. */
export function AttachmentReadReceipt({ reads }: { reads: AttachmentRead[] }) {
  const { t } = useTranslation('home')
  return (
    <ul className="sai-att-read" aria-label={t('attachments.read.aria')}>
      {reads.map((r) => {
        const name = r.display_name
        let line: string
        if (r.status === 'READ') {
          const pages = r.pages_shown?.length
            ? t('attachments.read.pages', { pages: r.pages_shown.join(', '), total: r.page_count ?? '?' })
            : ''
          const via = r.vision?.provider ? t('attachments.read.via', { route: `${r.vision.provider} · ${r.vision.model ?? ''}` }) : ''
          const empty = r.vision?.ocr_state === 'NO_VISIBLE_TEXT' ? t('attachments.read.noText') : ''
          line = [t(r.reused ? 'attachments.read.reused' : 'attachments.read.read', { name }), pages, via, empty]
            .filter(Boolean)
            .join(' · ')
        } else {
          line = t('attachments.read.unread', {
            name,
            reason: t(`attachments.reason.${r.failure_code}`, { defaultValue: t('attachments.reason.OTHER') }),
          })
        }
        return (
          <li key={r.attachment_id} className={r.status === 'READ' ? undefined : 'is-bad'}>
            {line}
          </li>
        )
      })}
    </ul>
  )
}
