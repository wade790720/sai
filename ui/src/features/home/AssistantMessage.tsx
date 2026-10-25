import { AnimatePresence } from 'framer-motion'
import { Check, Copy } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AttachmentReadReceipt } from './attachments/MessageAttachments'
import { ResearchCard } from './ResearchPanel'
import type { ResearchSummary } from '../../lib/runtimeApi'
import { GrowthReceipt } from './GrowthReceipt'
import { MarkdownMessage } from './MarkdownMessage'
import { copyText } from './copyText'
import { WhyPanel } from './WhyPanel'
import { useCognitionJobStatus } from './useCognitionJobStatus'
import type { ConversationMode } from './conversationMode'
import type { AttachmentRead, Citation, CognitionJobStatus, GrowthReceipt as Receipt, ReadSourceSummary } from '../../lib/runtimeApi'
import type { StreamMessage } from './types'
import { switchReasonKey, switchesOf } from '../sai-home/chat/modelSwitch'

/**
 * One Sai turn (UI-HCI-002): editorial prose, then a restrained action row,
 * then optional provenance. Why and Copy sit beneath the content and outside
 * the Markdown, so rendered headings and lists cannot push them anywhere odd.
 */
/** MODEL-CHAIN-001: "qwen3.8-max 額度用完，改用 deepseek-v4-pro", one line per switch this turn. */
function ModelSwitchLines({ raw }: { raw: unknown }) {
  const { t } = useTranslation('saiChat')
  const switches = switchesOf(raw)
  if (!switches.length) return null
  return (
    <>
      {switches.map((s, i) => (
        <p key={i} className="sai-msg__switch" role="note">
          {t('switch.line', { from: s.from, to: s.to, reason: t(`switch.${switchReasonKey(s.reason)}`) })}
        </p>
      ))}
    </>
  )
}

function ReadReceipt({ reads }: { reads: ReadSourceSummary[] }) {
  const { t } = useTranslation('home')
  return (
    <ul className="sai-read" aria-label={t('readNow.aria')}>
      {reads.map((r, i) => {
        const name = r.title || r.host || r.url
        const line =
          r.status === 'READ'
            ? r.kind === 'youtube'
              ? t('readNow.readTranscript', { name })
              : t(r.truncated ? 'readNow.readPartial' : 'readNow.read', { name })
            : r.status === 'METADATA_ONLY'
              ? t('readNow.titleOnly', { name })
              : t('readNow.failed', {
                  host: r.host || r.url,
                  reason: t(`readNow.reason.${r.failure_code}`, { defaultValue: t('readNow.reason.OTHER') }),
                })
        return (
          <li key={`${r.url}-${i}`} className={`sai-read__item is-${r.status.toLowerCase()}`}>
            <span className="sai-read__dot" aria-hidden />
            {line}
          </li>
        )
      })}
    </ul>
  )
}

export function AssistantMessage({
  message,
  mode,
  onWhyOpenChange,
  onTraceReplay,
  minimal = false,
}: {
  message: StreamMessage
  mode: ConversationMode
  onWhyOpenChange: (open: boolean) => void
  onTraceReplay: (runId: string) => void
  /** V4 home: the read receipt, Why and trace are summarised in one line
   *  under the message instead (plan principle 4), so they are not drawn here. */
  minimal?: boolean
}) {
  const { t } = useTranslation('home')
  const [whyOpen, setWhyOpen] = useState(false)
  const [copied, setCopied] = useState(false)

  // WORLD-001E.2: response-first cognition. cognition is absent entirely
  // for a turn where the answer itself errored (chat() never enqueues a
  // job then) or for any message from before this ticket shipped.
  const cognition = message.metadata?.cognition as
    | { job_id?: string; status?: CognitionJobStatus }
    | undefined
  const cognitionStatus = useCognitionJobStatus(cognition?.job_id, cognition?.status)

  // Tell the stage whether provenance is on screen, so Sai Core can enter its
  // "using context" state exactly while the user is looking at what it used.
  useEffect(() => {
    onWhyOpenChange(whyOpen)
    return () => onWhyOpenChange(false)
  }, [whyOpen, onWhyOpenChange])

  useEffect(() => {
    if (!copied) return
    const id = setTimeout(() => setCopied(false), 1600)
    return () => clearTimeout(id)
  }, [copied])

  const copy = useCallback(async () => {
    // The original raw text, not the rendered DOM — what Sai actually said.
    if (await copyText(message.content)) setCopied(true)
  }, [message.content])

  const reads = Array.isArray(message.metadata?.read_sources)
    ? (message.metadata.read_sources as ReadSourceSummary[])
    : []
  const fileReads = Array.isArray(message.metadata?.attachment_reads)
    ? (message.metadata.attachment_reads as AttachmentRead[])
    : []

  return (
    <div className="sai-msg sai-msg--sai">
      {/* RUNTIME-CHAT-002: what happened to the link, stated by the runtime
          itself — so "could not read it" never depends on the model saying so. */}
      {!minimal && reads.length > 0 && <ReadReceipt reads={reads} />}
      {/* RUNTIME-CHAT-003B/C/D: uploaded ≠ read — the runtime says which. */}
      {fileReads.length > 0 && <AttachmentReadReceipt reads={fileReads} />}
      {message.metadata?.research ? <ResearchCard run={message.metadata.research as ResearchSummary} /> : null}
      <MarkdownMessage
        content={message.content}
        citations={
          Array.isArray(message.metadata?.citations)
            ? (message.metadata.citations as Citation[])
            : undefined
        }
      />

      {/* REALUSE-CORR-001 A: the model ran out of output budget mid-answer.
          One quiet line — the reader needs to know the answer stopped rather
          than finished, not be interrupted by a card about it. */}
      {Boolean(message.metadata?.truncated) && (
        <p className="sai-msg__truncated">{t('response.truncated')}</p>
      )}
      <ModelSwitchLines raw={message.metadata?.model_switches} />

      {/* LIVING-003: what this turn changed in the Personal Universe. Absent
          from metadata whenever nothing durable happened, so an ordinary turn
          renders nothing rather than a card saying "no change". */}
      {message.metadata?.growth_receipt ? (
        <GrowthReceipt receipt={message.metadata.growth_receipt as Receipt} />
      ) : null}

      {/* WORLD-001E.2: response-first cognition — a quiet, non-blocking
          state only, never a progress percentage, never anything that
          could read as "the answer itself failed". Renders nothing once
          SUCCEEDED (the growth_receipt above, or the Personal World page
          on next visit, is where the actual result shows up). */}
      {cognitionStatus === 'PENDING' || cognitionStatus === 'RUNNING' ? (
        <p className="sai-msg__cognition-status">{t('cognition.updating')}</p>
      ) : (cognitionStatus as string) === 'ENQUEUE_FAILED' ? (
        // RUNTIME-DURABILITY-001: the answer is saved; only its background
        // job is not queued yet (a same-id retry adds it).
        <p className="sai-msg__cognition-status">{t('cognition.notQueued')}</p>
      ) : cognitionStatus === 'FAILED' ? (
        <p className="sai-msg__cognition-status sai-msg__cognition-status--failed">
          {t('cognition.failed')}
        </p>
      ) : null}

      <div className="sai-msg__actions">
        {!minimal && message.run_id && (
          <button
            type="button"
            className="sai-msg__action"
            onClick={() => setWhyOpen((v) => !v)}
            aria-expanded={whyOpen}
          >
            {whyOpen ? t('why.hide') : t('why.show')}
          </button>
        )}
        {!minimal && message.run_id && (
          // WORLD-UI-003: the recorded execution path of this turn (modules,
          // order, provider, counts) — replayed under Sai Core. Not reasoning.
          <button type="button" className="sai-msg__action" onClick={() => onTraceReplay(message.run_id!)}>
            {t('circuit.traceAction')}
          </button>
        )}
        <button
          type="button"
          className="sai-msg__action"
          onClick={() => void copy()}
          aria-label={t('actions.copyResponse')}
        >
          {copied ? <Check size={12} strokeWidth={2.2} /> : <Copy size={12} strokeWidth={1.7} />}
          {copied ? t('actions.copied') : t('actions.copy')}
        </button>
      </div>

      <AnimatePresence initial={false}>
        {whyOpen && message.run_id && (
          <WhyPanel
            key="why"
            runId={message.run_id}
            dense={mode === 'compact'}
            onClose={() => setWhyOpen(false)}
          />
        )}
      </AnimatePresence>
    </div>
  )
}
