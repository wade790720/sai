/**
 * Developer mode only: every shared component with each variant and state, in the dark and the light theme.
 * Hover, keyboard focus and pressed are live states; a reader sees them with the mouse and the Tab key.
 */
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { MoreHorizontal, Pin, Trash2 } from 'lucide-react'
import { Badge, type BadgeTone } from '../Badge'
import { Button, type ButtonVariant } from '../Button'
import { Card } from '../Card'
import { Checkbox } from '../Checkbox'
import { Dialog } from '../Dialog'
import { EmptyState } from '../EmptyState'
import { HoldButton } from '../HoldButton'
import { IconButton } from '../IconButton'
import { Input } from '../Input'
import { Link } from '../Link'
import { Menu } from '../Menu'
import { Select } from '../Select'
import { Skeleton } from '../Skeleton'
import { Spinner } from '../Spinner'
import { Switch } from '../Switch'
import { Tabs } from '../Tabs'
import { ThoughtLine } from '../ThoughtLine'
import { Textarea } from '../Textarea'
import { Toast, type ToastCloseReason } from '../Toast'
import { Tooltip } from '../Tooltip'
import './showcase.css'

const BUTTONS: ButtonVariant[] = ['primary', 'secondary', 'text', 'danger']
const TONES: BadgeTone[] = ['neutral', 'accent', 'success', 'warning', 'error']

function Section({ name, children }: { name: string; children: ReactNode }) {
  return (
    <section className="sai-showcase__section" data-component={name}>
      <h2>{name}</h2>
      {children}
    </section>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="sai-showcase__row">
      <span className="sai-showcase__label">{label}</span>
      <div className="sai-showcase__samples">{children}</div>
    </div>
  )
}

export function Showcase() {
  const { t: tr } = useTranslation('common')
  const t = (key: string, options?: Record<string, string>) => tr(`showcase.${key}`, options)
  const [light, setLight] = useState(false)
  const [on, setOn] = useState(true)
  const [checked, setChecked] = useState(true)
  const [pinned, setPinned] = useState(true)
  const [region, setRegion] = useState('a')
  const [tab, setTab] = useState('overview')
  const [dialog, setDialog] = useState<'center' | 'drawer' | null>(null)
  const [picked, setPicked] = useState('')
  const [still, setStill] = useState(false)
  const [thinking, setThinking] = useState(true)
  const [deleted, setDeleted] = useState(0)
  const [notice, setNotice] = useState<'info' | 'error' | null>(null)
  const [closedBy, setClosedBy] = useState<ToastCloseReason | null>(null)
  const noop = () => undefined

  const regions = [
    { value: 'a', label: t('regionA') },
    { value: 'b', label: t('regionB') },
    { value: 'c', label: t('regionC') },
    { value: 'd', label: t('regionD'), disabled: true },
  ]
  const tabs = [
    { id: 'overview', label: t('tabOverview') },
    { id: 'sources', label: t('tabSources') },
    { id: 'settings', label: t('tabSettings') },
    { id: 'archived', label: t('tabArchived'), disabled: true },
  ]
  const steps = [t('step1'), t('step2'), t('step3')]
  const said = (seconds: number) => t('thoughtAnnounce', { seconds: seconds.toFixed(1) })
  const menuItems = [
    { key: 'rename', label: t('rename'), onSelect: () => setPicked('rename') },
    { key: 'delete', label: t('delete'), onSelect: () => setPicked('delete'), danger: true },
  ]

  return (
    <div className={still ? 'v84-workspace sai-showcase rm' : 'v84-workspace sai-showcase'} data-theme={light ? 'light' : 'dark'} data-testid="component-showcase">
      <header className="sai-showcase__head">
        <div>
          <h1>{t('title')}</h1>
          <p>{t('lead')}</p>
        </div>
        <div className="sai-showcase__switches">
          <label className="sai-showcase__theme">
            <Switch checked={light} onChange={setLight} data-testid="showcase-theme" />
            {t('lightTheme')}
          </label>
          <label className="sai-showcase__theme">
            <Switch checked={still} onChange={setStill} data-testid="showcase-still" />
            {t('reduceMotion')}
          </label>
        </div>
      </header>

      <Section name="Switch">
        <Row label={t('default')}>
          <Switch checked={on} onChange={setOn} label={on ? t('on') : t('off')} />
        </Row>
        <Row label={t('on')}><Switch checked onChange={noop} label={t('on')} /></Row>
        <Row label={t('off')}><Switch checked={false} onChange={noop} label={t('off')} /></Row>
        <Row label={t('disabled')}>
          <Switch checked onChange={noop} label={t('on')} disabled />
          <Switch checked={false} onChange={noop} label={t('off')} disabled />
        </Row>
      </Section>

      <Section name="Button">
        {BUTTONS.map((v) => (
          <Row key={v} label={t(v)}>
            <Button variant={v}>{v === 'danger' ? t('delete') : v === 'primary' ? t('save') : t('cancel')}</Button>
            <Button variant={v} disabled>{t('disabled')}</Button>
            <Button variant={v} busy>{t('busy')}</Button>
          </Row>
        ))}
      </Section>

      <Section name="IconButton">
        <Row label={t('default')}><IconButton label={t('more')}><MoreHorizontal size={16} aria-hidden="true" /></IconButton></Row>
        <Row label={t('selected')}>
          <IconButton label={t('pin')} pressed={pinned} onClick={() => setPinned(!pinned)}><Pin size={16} aria-hidden="true" /></IconButton>
        </Row>
        <Row label={t('disabled')}><IconButton label={t('more')} disabled><MoreHorizontal size={16} aria-hidden="true" /></IconButton></Row>
      </Section>

      <Section name="Link">
        <Row label={t('body')}>
          <Link href="#showcase">{t('learnMore')}</Link>
          <Link onClick={noop}>{t('learnMore')}</Link>
        </Row>
        <Row label={t('quiet')}><Link variant="quiet" href="#showcase">{t('learnMore')}</Link></Row>
      </Section>

      <Section name="Select">
        <Row label={t('default')}><Select value={region} options={regions} onChange={setRegion} label={t('region')} testId="showcase-select" /></Row>
        <Row label={t('disabled')}><Select value="a" options={regions} onChange={noop} label={t('region')} disabled /></Row>
      </Section>

      <Section name="Menu">
        <Row label={t('default')}>
          <Menu label={t('more')} items={menuItems} testId="showcase-menu">{t('more')}</Menu>
          {picked && <Badge>{t(picked)}</Badge>}
        </Row>
        <Row label={t('disabled')}><Menu label={t('more')} items={menuItems} disabled>{t('more')}</Menu></Row>
      </Section>

      <Section name="Checkbox">
        <Row label={t('default')}><Checkbox checked={checked} onChange={setChecked} label={t('checked')} /></Row>
        <Row label={t('checked')}><Checkbox checked onChange={noop} label={t('checked')} /></Row>
        <Row label={t('mixed')}><Checkbox checked={false} indeterminate onChange={noop} label={t('mixed')} /></Row>
        <Row label={t('disabled')}>
          <Checkbox checked onChange={noop} label={t('checked')} disabled />
          <Checkbox checked={false} onChange={noop} label={t('off')} disabled />
        </Row>
      </Section>

      <Section name="Input">
        <Row label={t('text')}><Input aria-label={t('name')} placeholder={t('placeholder')} /></Row>
        <Row label={t('password')}><Input variant="password" aria-label={t('password')} defaultValue="sai-secret" /></Row>
        <Row label={t('search')}><Input variant="search" aria-label={t('search')} placeholder={t('search')} /></Row>
        <Row label={t('error')}><Input invalid aria-label={t('name')} defaultValue={t('placeholder')} /></Row>
        <Row label={t('readonly')}><Input readOnly aria-label={t('name')} defaultValue={t('regionA')} /></Row>
        <Row label={t('disabled')}><Input disabled aria-label={t('name')} defaultValue={t('regionA')} /></Row>
      </Section>

      <Section name="Textarea">
        <Row label={t('default')}><Textarea aria-label={t('notes')} placeholder={t('placeholder')} /></Row>
        <Row label={t('error')}><Textarea invalid aria-label={t('notes')} defaultValue={t('placeholder')} /></Row>
        <Row label={t('readonly')}><Textarea readOnly aria-label={t('notes')} defaultValue={t('cardPlain')} /></Row>
        <Row label={t('disabled')}><Textarea disabled aria-label={t('notes')} defaultValue={t('cardPlain')} /></Row>
      </Section>

      <Section name="Badge">
        <Row label={t('default')}>{TONES.map((tone) => <Badge key={tone} tone={tone}>{t(tone)}</Badge>)}</Row>
      </Section>

      <Section name="Tabs">
        <Row label={t('default')}>
          <Tabs tabs={tabs} value={tab} onChange={setTab} label={t('tabs')}>
            <p className="sai-showcase__panel">{t('panel', { name: tabs.find((x) => x.id === tab)?.label ?? '' })}</p>
          </Tabs>
        </Row>
      </Section>

      <Section name="Card">
        <Row label={t('default')}>
          <Card>{t('cardPlain')}<Card variant="inset">{t('cardInset')}</Card></Card>
        </Row>
      </Section>

      <Section name="Dialog">
        <Row label={t('center')}><Button onClick={() => setDialog('center')} data-testid="showcase-dialog">{t('openDialog')}</Button></Row>
        <Row label={t('drawer')}><Button onClick={() => setDialog('drawer')}>{t('openDrawer')}</Button></Row>
        <Dialog
          open={dialog !== null}
          variant={dialog ?? 'center'}
          title={t('dialogTitle')}
          closeLabel={t('close')}
          onClose={() => setDialog(null)}
          footer={<div className="sai-showcase__actions">
            <Button variant="text" onClick={() => setDialog(null)}>{t('cancel')}</Button>
            <Button variant="primary" onClick={() => setDialog(null)}>{t('save')}</Button>
          </div>}
        >
          <div className="sai-showcase__dialog">
            <p>{t('dialogBody')}</p>
            <Input aria-label={t('name')} defaultValue={t('regionA')} />
          </div>
        </Dialog>
      </Section>

      <Section name="Tooltip">
        <Row label={t('top')}><Tooltip label={t('tooltipText')}><Button>{t('tooltipTop')}</Button></Tooltip></Row>
        <Row label={t('bottom')}><Tooltip label={t('tooltipText')} side="bottom"><Button>{t('tooltipBottom')}</Button></Tooltip></Row>
      </Section>

      <Section name="Toast">
        <Row label={t('info')}><Toast>{t('toast')}</Toast></Row>
        <Row label={t('error')}><Toast tone="error">{t('toastError')}</Toast></Row>
        <Row label={t('closable')}>
          <Button onClick={() => { setClosedBy(null); setNotice('info') }} data-testid="showcase-toast-open">{t('toastShow')}</Button>
          <Button onClick={() => { setClosedBy(null); setNotice('error') }} data-testid="showcase-toast-open-error">{t('toastShowError')}</Button>
          {closedBy && <Badge>{t('toastClosed', { reason: t('reason_' + closedBy) })}</Badge>}
        </Row>
        <Row label="">
          <div className="sai-showcase__toast-slot">
            {notice && (
              <Toast key={notice} tone={notice} duration={6000} closeLabel={t('close')} onClose={(reason) => { setNotice(null); setClosedBy(reason) }}>
                {notice === 'error' ? t('toastError') : t('toast')}
              </Toast>
            )}
          </div>
        </Row>
      </Section>

      <Section name="EmptyState">
        <Row label={t('default')}>
          <Card><EmptyState title={t('emptyTitle')} action={<Button variant="primary">{t('emptyAction')}</Button>}>{t('emptyText')}</EmptyState></Card>
        </Row>
      </Section>

      <Section name="Spinner">
        <Row label={t('small')}><Spinner size="sm" label={t('loading')} /></Row>
        <Row label={t('medium')}><Spinner label={t('loading')} /></Row>
      </Section>

      <Section name="Skeleton">
        <Row label={t('default')}>
          <div className="sai-showcase__skeleton" aria-busy="true" aria-label={t('loading')}>
            <Skeleton width="60%" />
            <Skeleton width="90%" />
            <Skeleton width="40%" />
          </div>
        </Row>
      </Section>

      <Section name="ThoughtLine">
        <Row label={t('thinkingState')}><ThoughtLine working label={t('thinking')} doneLabel={t('thoughtDone')} announce={said} steps={steps} /></Row>
        <Row label={t('doneState')}><ThoughtLine working={false} elapsed={4.2} label={t('thinking')} doneLabel={t('thoughtDone')} announce={said} steps={steps} /></Row>
        <Row label={t('noSteps')}><ThoughtLine working label={t('thinking')} doneLabel={t('thoughtDone')} announce={said} /></Row>
        <Row label={t('live')}>
          <ThoughtLine working={thinking} label={t('thinking')} doneLabel={t('thoughtDone')} announce={said} steps={steps} />
          <Button onClick={() => setThinking(!thinking)} data-testid="showcase-thought-toggle">{thinking ? t('finish') : t('thinkAgain')}</Button>
        </Row>
      </Section>

      <Section name="HoldButton">
        <Row label={t('default')}>
          <HoldButton confirmLabel={t('holdConfirm')} doneLabel={t('holdDone')} hint={t('holdHint')} progressLabel={t('holdProgress')} onConfirm={() => setDeleted((n) => n + 1)}>
            <Trash2 size={14} aria-hidden="true" />{t('holdDelete')}
          </HoldButton>
          <span data-testid="showcase-hold-count"><Badge>{t('deletedCount', { count: String(deleted) })}</Badge></span>
        </Row>
        <Row label={t('disabled')}>
          <HoldButton disabled confirmLabel={t('holdConfirm')} doneLabel={t('holdDone')} hint={t('holdHint')} progressLabel={t('holdProgress')} onConfirm={noop}>
            <Trash2 size={14} aria-hidden="true" />{t('holdDelete')}
          </HoldButton>
        </Row>
      </Section>
    </div>
  )
}
