import { Check, Copy } from 'lucide-react'
import { memo, useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../components/Button'
import { Link } from '../../components/Link'
import { AttachmentReadReceipt } from './attachments/MessageAttachments'
import { ResearchCard } from './ResearchPanel'
import type { ResearchSummary } from '../../lib/runtimeApi'
import { GrowthReceipt } from './GrowthReceipt'
import { MarkdownMessage } from './MarkdownMessage'
import { copyText } from './copyText'
import { useCognitionJobStatus } from './useCognitionJobStatus'
import type { AttachmentRead, Citation, CognitionJobStatus, GrowthReceipt as Receipt } from '../../lib/runtimeApi'
import type { StreamMessage } from './types'
import { switchReasonKey, switchesOf } from '../sai-home/chat/modelSwitch'
import { modelName, providerName } from '../../lib/engineName'

function ModelSwitchLines({ raw }: { raw: unknown }) {
  const { t } = useTranslation('saiChat')
  const switches = switchesOf(raw)
  if (!switches.length) return null
  return (
    <>
      {switches.map((s, i) => (
        <p key={i} className="sai-msg__switch" role="note">
          {t('switch.line', { from: s.provider === 'local_openai_compatible' ? providerName(s.provider, undefined, s.from) : (modelName(s.from) || providerName(s.provider)), to: modelName(s.to) || t('switch.subscription'), reason: t(`switch.${switchReasonKey(s.reason)}`) })}
          {s.fewerSources && t('switch.fewerSources')}
        </p>
      ))}
    </>
  )
}

const FAILURE_CODES = new Set(['QUOTA_EXHAUSTED', 'BILLING_REQUIRED', 'AUTH_FAILED', 'NOT_CONFIGURED', 'RATE_LIMITED', 'EMPTY_ANSWER'])

function TurnFailure({ code, errors }: { code: unknown; errors: unknown }) {
  const { t } = useTranslation('saiChat')
  const raw = Array.isArray(errors) ? errors.filter((e): e is string => typeof e === 'string' && e !== '') : []
  return (
    <div className="sai-msg__failure">
      <p>
        {t(`failure.${typeof code === 'string' && FAILURE_CODES.has(code) ? code : 'other'}`)}{' '}
        <Link href="#/settings">{t('failure.settings')}</Link>
      </p>
      {raw.length > 0 && (
        <details className="sai-msg__failure-detail">
          <summary>{t('failure.detail')}</summary>
          {raw.map((e, i) => <p key={i}>{e}</p>)}
        </details>
      )}
    </div>
  )
}

/** UI-HCI-002: Copy sits outside the Markdown, so rendered headings and lists cannot move it. */
export const AssistantMessage = memo(function AssistantMessage({ message }: { message: StreamMessage }) {
  const { t } = useTranslation('home')
  const [copied, setCopied] = useState(false)

  // WORLD-001E.2: cognition is absent when the answer errored (chat() enqueues no job) or the message predates this ticket.
  const cognition = message.metadata?.cognition as
    | { job_id?: string; status?: CognitionJobStatus }
    | undefined
  const cognitionStatus = useCognitionJobStatus(cognition?.job_id, cognition?.status)

  useEffect(() => {
    if (!copied) return
    const id = setTimeout(() => setCopied(false), 1600)
    return () => clearTimeout(id)
  }, [copied])

  const copy = useCallback(async () => {
    if (await copyText(message.content)) setCopied(true)
  }, [message.content])

  const fileReads = Array.isArray(message.metadata?.attachment_reads)
    ? (message.metadata.attachment_reads as AttachmentRead[])
    : []
  const failed = message.metadata?.status === 'error'

  return (
    <div className="sai-msg sai-msg--sai">
      {/* RUNTIME-CHAT-003B/C/D: an uploaded file is not a read one; the runtime reports which. */}
      {fileReads.length > 0 && <AttachmentReadReceipt reads={fileReads} />}
      {message.metadata?.research ? (
        <ResearchCard
          run={message.metadata.research as ResearchSummary}
          citations={
            Array.isArray(message.metadata?.citations)
              ? (message.metadata.citations as Citation[])
              : undefined
          }
        />
      ) : null}
      {failed ? <TurnFailure code={message.metadata?.error_code} errors={message.metadata?.errors} /> : (
        <MarkdownMessage
          content={message.content}
          citations={
            Array.isArray(message.metadata?.citations)
              ? (message.metadata.citations as Citation[])
              : undefined
          }
          catalogIds={
            Array.isArray(message.metadata?.cite_ids)
              ? (message.metadata.cite_ids as string[])
              : undefined
          }
        />
      )}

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

      {!failed && <div className="sai-msg__actions">
        <Button variant="text" onClick={() => void copy()} aria-label={t('actions.copyResponse')}>
          {copied ? <Check size={12} strokeWidth={2.2} aria-hidden /> : <Copy size={12} strokeWidth={1.7} aria-hidden />}
          {copied ? t('actions.copied') : t('actions.copy')}
        </Button>
      </div>}
    </div>
  )
})
