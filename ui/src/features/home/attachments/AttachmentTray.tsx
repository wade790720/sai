import { FileText, Image as ImageIcon, RotateCcw, X } from 'lucide-react'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge } from '../../../components/Badge'
import { Checkbox } from '../../../components/Checkbox'
import { IconButton } from '../../../components/IconButton'
import { Link } from '../../../components/Link'
import type { AttachmentsApi } from './useAttachments'
import type { Chip, EgressRoute } from './model'
import './attachments.css'

/**
 * The composer's attachment row (RUNTIME-CHAT-003D): one chip per file, its
 * true state in words (never colour alone), remove / retry per chip, and — when
 * an uploaded image would leave this machine — who would receive what.
 */

function size(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`
  return `${bytes} B`
}

function ChipView({ chip, preview, api }: { chip: Chip; preview?: string; api: AttachmentsApi }) {
  const { t } = useTranslation('home')
  const kind = chip.family ? t(`attachments.kind.${chip.family}`) : t('attachments.kind.unknown')
  const status =
    chip.status === 'uploading'
      ? t('attachments.status.uploading')
      : chip.status === 'uploaded'
        ? chip.family === 'image'
          ? t('attachments.status.uploadedImage')
          : t('attachments.status.uploaded')
        : chip.status === 'removing'
          ? t('attachments.status.removing')
          : t(`attachments.error.${chip.error}`, { defaultValue: t('attachments.error.other') })
  const tone = chip.status === 'failed' || chip.status === 'rejected' ? 'bad' : chip.status === 'uploaded' ? 'ok' : 'busy'
  const Icon = chip.family === 'image' ? ImageIcon : FileText
  return (
    <li className={`sai-att__chip is-${tone}`}>
      {preview ? (
        <img className="sai-att__thumb" src={preview} alt="" />
      ) : (
        <span className="sai-att__icon" aria-hidden>
          <Icon size={15} strokeWidth={1.7} />
        </span>
      )}
      <span className="sai-att__text">
        <span className="sai-att__name" title={chip.name}>
          {chip.name}
        </span>
        <span className="sai-att__meta">
          {kind} · {size(chip.size)} · <Badge dot tone={tone === 'bad' ? 'error' : tone === 'ok' ? 'success' : 'neutral'}>{status}</Badge>
        </span>
      </span>
      {chip.status === 'failed' && chip.retryable && (
        <IconButton onClick={() => api.retry(chip.key)} label={t('attachments.retryLabel', { name: chip.name })}>
          <RotateCcw size={13} strokeWidth={1.9} aria-hidden />
        </IconButton>
      )}
      <IconButton onClick={() => api.remove(chip.key)} disabled={chip.status === 'removing'} label={t('attachments.removeLabel', { name: chip.name })}>
        <X size={13} strokeWidth={2} aria-hidden />
      </IconButton>
    </li>
  )
}

const routeText = (r: EgressRoute) => `${r.provider} · ${r.model}${r.egress_host ? `（${r.egress_host}）` : ''}`

function EgressNotice({ api }: { api: AttachmentsApi }) {
  const { t } = useTranslation('home')
  const checkboxId = useId()
  const images = api.chips.filter((c) => c.status === 'uploaded' && c.family === 'image')
  if (!images.length) return null
  if (!api.routes.length) {
    return <p className="sai-att__notice" role="note">{t('attachments.egress.none')}</p>
  }
  const [first, ...fallbacks] = api.routes
  const answer = api.answerRoute
  return (
    <div className="sai-att__notice" role="group" aria-label={t('attachments.egress.title')}>
      <p>{t('attachments.egress.image', { route: routeText(first) })}</p>
      {fallbacks.length > 0 && <p>{t('attachments.egress.fallback', { routes: fallbacks.map(routeText).join('、') })}</p>}
      <p>
        {answer
          ? t(answer.external === false ? 'attachments.egress.textLocal' : 'attachments.egress.text', { route: routeText(answer) })
          : t('attachments.egress.textUnknown')}
      </p>
      {api.approvalChanged && <p className="sai-att__warn">{t('attachments.egress.changed')}</p>}
      <label className="sai-att__consent" htmlFor={checkboxId}>
        <Checkbox id={checkboxId} checked={api.approved} onChange={api.setApproved} />
        <span>{t('attachments.egress.approve')}</span>
      </label>
      {!api.approved && <p className="sai-att__muted">{t('attachments.egress.notApproved')}</p>}
    </div>
  )
}

function DeliveryBanner({ api }: { api: AttachmentsApi }) {
  const { t } = useTranslation('home')
  const d = api.delivery
  if (!d) return null
  return (
    <div className="sai-att__delivery" role="status">
      <span>
        {d.kind === 'failed'
          ? t('attachments.delivery.failed', {
              reason: d.code ? t(`attachments.error.${d.code}`, { defaultValue: t('input.rejected') }) : t('input.rejected'),
            })
          : d.kind === 'checking'
            ? t('attachments.delivery.checking')
            : d.kind === 'not_delivered'
              ? t('attachments.delivery.notDelivered')
              : d.kind === 'unanswered'
                ? t('attachments.delivery.unanswered')
                : t('attachments.delivery.unknown')}
      </span>
      {d.kind === 'unknown' && api.onReconcile && (
        <Link onClick={api.onReconcile}>{t('attachments.delivery.check')}</Link>
      )}
      {(d.kind === 'not_delivered' || d.kind === 'failed' || d.kind === 'unanswered') && api.onResend && (
        <Link onClick={api.onResend}>{t('attachments.delivery.resend')}</Link>
      )}
    </div>
  )
}

export function AttachmentTray({ api }: { api: AttachmentsApi }) {
  const { t } = useTranslation('home')
  return (
    <div className="sai-att">
      {/* One polite line, rewritten per change — never a stream of announcements. */}
      <span className="sai-att__sr" aria-live="polite">{api.announcement}</span>
      <DeliveryBanner api={api} />
      {api.chips.length > 0 && (
        <ul className="sai-att__list" aria-label={t('attachments.listLabel', { count: api.chips.length })}>
          {api.chips.map((c) => (
            <ChipView key={c.key} chip={c} preview={api.previews[c.key]} api={api} />
          ))}
        </ul>
      )}
      <EgressNotice api={api} />
    </div>
  )
}
