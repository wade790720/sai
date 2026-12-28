import { FileText, Image as ImageIcon, RotateCcw, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge } from '../../../components/Badge'
import { Checkbox } from '../../../components/Checkbox'
import { IconButton } from '../../../components/IconButton'
import { Link } from '../../../components/Link'
import { whereTo } from '../../../lib/engineName'
import type { AttachmentsApi } from './useAttachments'
import { routeKey, routeName, type Chip, type EgressRoute } from './model'
import './attachments.css'

/* RUNTIME-CHAT-003D: each chip states its state in words, never colour alone. */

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

const routeText = (r: EgressRoute) => `${routeName(r)}${r.egress_host && r.egress_host !== 'unknown' ? `（${r.egress_host}）` : ''}`

function RouteConsent({ api, route }: { api: AttachmentsApi; route: EgressRoute }) {
  const { t } = useTranslation('home')
  return (
    <label className="sai-att__consent">
      <Checkbox checked={api.isApproved(route)} onChange={(on) => api.setApproved(route, on)} />
      <span>{t('attachments.egress.approveRoute', { route: routeText(route), where: whereTo(route.local) })}</span>
    </label>
  )
}

function EgressNotice({ api }: { api: AttachmentsApi }) {
  const { t } = useTranslation('home')
  const images = api.chips.filter((c) => c.status === 'uploaded' && c.family === 'image')
  if (!images.length) return null
  if (!api.routes.length) {
    return <p className="sai-att__notice" role="note">{t('attachments.egress.none')}</p>
  }
  const answer = api.answerRoute
  return (
    <div className="sai-att__notice" role="group" aria-label={t('attachments.egress.title')}>
      {api.routes.map((r) => <RouteConsent key={routeKey(r)} api={api} route={r} />)}
      {api.approved.length > 0 && (
        <p>{t('attachments.egress.image', { routes: api.approved.map(routeText).join(t('attachments.egress.listSeparator')) })}</p>
      )}
      {api.approved.length > 1 && <p>{t('attachments.egress.fallback')}</p>}
      <p>
        {answer
          ? t(`attachments.egress.${answer.external === false ? 'textLocal' : answer.local ? 'textMixed' : 'text'}`, { route: routeText(answer) })
          : t('attachments.egress.textUnknown')}
      </p>
      {api.approvalChanged && <p className="sai-att__warn">{t('attachments.egress.changed')}</p>}
      {!api.approved.length && <p className="sai-att__muted">{t('attachments.egress.notApproved')}</p>}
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
      <span className="sai-att__sr" aria-live="polite">{api.announcement}</span>
      <DeliveryBanner api={api} />
      {api.chips.length > 0 && <p className="sai-att__scope">{t('attachments.scope')}</p>}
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
