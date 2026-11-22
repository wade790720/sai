import { AnimatePresence } from 'framer-motion'
import { Check, Copy } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../components/Button'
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

/** One Sai turn (UI-HCI-002). Why and Copy sit outside the Markdown, so rendered headings and lists cannot move them. */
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
  /** Hides the read receipt, Why and trace; the V4 home summarises them in one line under the message (plan principle 4). */
  minimal?: boolean
}) {
  const { t } = useTranslation('home')
  const [whyOpen, setWhyOpen] = useState(false)
  const [copied, setCopied] = useState(false)

  // WORLD-001E.2: cognition is absent when the answer errored (chat() enqueues no job) or the message predates this ticket.
  const cognition = message.metadata?.cognition as
    | { job_id?: string; status?: CognitionJobStatus }
    | undefined
  const cognitionStatus = useCognitionJobStatus(cognition?.job_id, cognition?.status)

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
      {/* RUNTIME-CHAT-002: the runtime, not the model, reports what happened to each link. */}
      {!minimal && reads.length > 0 && <ReadReceipt reads={reads} />}
      {/* RUNTIME-CHAT-003B/C/D: an uploaded file is not a read one; the runtime reports which. */}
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

      {/* REALUSE-CORR-001 A: the model hit its output budget; one line says the answer stopped, no card. */}
      {Boolean(message.metadata?.truncated) && (
        <p className="sai-msg__truncated">{t('response.truncated')}</p>
      )}
      <ModelSwitchLines raw={message.metadata?.model_switches} />

      {/* LIVING-003: the runtime omits growth_receipt when nothing durable changed. */}
      {message.metadata?.growth_receipt ? (
        <GrowthReceipt receipt={message.metadata.growth_receipt as Receipt} />
      ) : null}

      {/* WORLD-001E.2: a quiet status line, never a percentage or anything that reads as a failed answer; SUCCEEDED renders nothing. */}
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
          <Button variant="text" onClick={() => setWhyOpen((v) => !v)} aria-expanded={whyOpen}>
            {whyOpen ? t('why.hide') : t('why.show')}
          </Button>
        )}
        {!minimal && message.run_id && (
          // WORLD-UI-003: the recorded execution path of this turn (modules,
          // order, provider, counts), replayed under Sai Core. Not reasoning.
          <Button variant="text" onClick={() => onTraceReplay(message.run_id!)}>
            {t('circuit.traceAction')}
          </Button>
        )}
        <Button variant="text" onClick={() => void copy()} aria-label={t('actions.copyResponse')}>
          {copied ? <Check size={12} strokeWidth={2.2} aria-hidden /> : <Copy size={12} strokeWidth={1.7} aria-hidden />}
          {copied ? t('actions.copied') : t('actions.copy')}
        </Button>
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
