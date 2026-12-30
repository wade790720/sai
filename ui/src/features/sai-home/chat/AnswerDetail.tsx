import { motion, useReducedMotion } from 'framer-motion'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import type { Citation, CognitionJobStatus, GrowthReceipt as Receipt, ReadSourceSummary } from '../../../lib/runtimeApi'
import { retrievalFallback } from '../../../lib/retrievalFallback'
import { GrowthReceipt } from '../../home/GrowthReceipt'
import type { StreamMessage } from '../../home/types'
import { useCognitionJobStatus } from '../../home/useCognitionJobStatus'
import { WhyPanel } from '../../home/WhyPanel'
import { SourceMix } from './AnswerShape'
import { Hints } from './Hints'
import { ModelSwitchLines } from './ModelSwitchLines'
import { RelatedBlock } from './RelatedBlock'
import { useHints } from './useHints'

function CognitionLine({ raw }: { raw: unknown }) {
  const { t } = useTranslation('home')
  const job = raw as { job_id?: string; status?: CognitionJobStatus } | undefined
  const status = useCognitionJobStatus(job?.job_id, job?.status) as string | undefined
  if (status === 'PENDING' || status === 'RUNNING') return <p className="sai-msg__cognition-status">{t('cognition.updating')}</p>
  // RUNTIME-DURABILITY-001: the answer is saved; only its background job is not queued yet (a same-id retry adds it).
  if (status === 'ENQUEUE_FAILED') return <p className="sai-msg__cognition-status">{t('cognition.notQueued')}</p>
  if (status === 'FAILED') return <p className="sai-msg__cognition-status sai-msg__cognition-status--failed">{t('cognition.failed')}</p>
  return null
}

/**
 * How Sai made one answer. Mount it only while open: the hints are looked up when it mounts.
 * It takes focus when it opens, so Escape reaches the parent's row even where a click does not focus the toggle (Safari).
 */
export function AnswerDetail({ message, runId }: { message: StreamMessage; runId: string }) {
  const { t } = useTranslation('saiChat')
  const root = useRef<HTMLDivElement>(null)
  const reduced = useReducedMotion()
  useEffect(() => { root.current?.focus({ preventScroll: true }) }, [])
  const meta = message.metadata
  const [hints, rate] = useHints(meta?.status === 'error' ? null : runId)
  const citations = Array.isArray(meta?.citations) ? (meta.citations as Citation[]) : []
  const reads = Array.isArray(meta?.read_sources) ? (meta.read_sources as ReadSourceSummary[]) : []
  const cited = new Set(citations.map((c) => c.url))
  const uncited = reads.filter((r) => !cited.has(r.final_url || r.url))
  const readOk = reads.filter((r) => r.status !== 'FAILED').length
  const aboutYou = meta?.about_you_used as { headings?: string[] } | undefined
  const headings = Array.isArray(aboutYou?.headings) ? aboutYou.headings.filter((h) => typeof h === 'string' && h) : []
  const fallback = retrievalFallback(meta?.retrieval)

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: reduced ? 0 : 0.24, ease: [0.22, 1, 0.36, 1] }}
      className="sn-chat-detail"
      data-testid="answer-detail"
      ref={root}
      tabIndex={-1}
    >
      {fallback && (
        <p className="sn-chat-retrieval-fallback" role="status" data-testid="retrieval-fallback" data-reason={fallback.reason}>
          {t(`retrievalFallback.${fallback.reason}`)}
        </p>
      )}
      <ModelSwitchLines raw={meta?.model_switches} className="sai-msg__switch" />
      <SourceMix message={message} />
      <RelatedBlock raw={meta?.relate} citations={citations} />
      <Hints hints={hints} rate={rate} />
      {reads.length > 0 && (
        <div>
          <p className="sn-chat-used-note"><i aria-hidden />{readOk ? t('used.web', { count: readOk }) : t('used.webFailed', { count: reads.length })}</p>
          {uncited.length > 0 && <ul className="sn-chat-used-list">
            {uncited.map((r, i) => (
              <li key={`${r.url}-${i}`} className={r.status === 'FAILED' ? 'is-failed' : undefined}>
                {r.host || r.url}
                {r.status === 'FAILED' && ` · ${t(r.failure_code === 'CERTIFICATE_FILE' ? 'used.certificateFile' : 'used.couldNotOpen')}`}
              </li>
            ))}
          </ul>}
        </div>
      )}
      {aboutYou && (
        <p className="sn-chat-used-note" data-testid="about-you-used"><i aria-hidden />
          {headings.length ? t('used.aboutYouHeadings', { headings: headings.join(t('saiShell:library.listSep')) }) : t('used.aboutYou')}
        </p>
      )}
      {Boolean(meta?.portrait_used) && (
        <p className="sn-chat-used-note" data-testid="portrait-used"><i aria-hidden />{t('used.portrait')}</p>
      )}
      {/* LIVING-003: the runtime omits growth_receipt when nothing durable changed. */}
      {meta?.growth_receipt ? <GrowthReceipt receipt={meta.growth_receipt as Receipt} /> : null}
      <CognitionLine raw={meta?.cognition} />
      <WhyPanel runId={runId} />
    </motion.div>
  )
}
