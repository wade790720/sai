/**
 * Developer mode only: every shared component with each variant and state, in the dark and the light theme.
 * Hover, keyboard focus and pressed are live states; a reader sees them with the mouse and the Tab key.
 */
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowUp, MoreHorizontal, Pin, Plus, Search } from 'lucide-react'
import { Badge, type BadgeTone } from '../Badge'
import { Button, type ButtonVariant } from '../Button'
import { Card } from '../Card'
import { Checkbox } from '../Checkbox'
import { Dialog } from '../Dialog'
import { EmptyState } from '../EmptyState'
import { IconButton } from '../IconButton'
import { Input } from '../Input'
import { Link } from '../Link'
import { Menu } from '../Menu'
import { Radio } from '../Radio'
import { RowButton } from '../RowButton'
import { Select } from '../Select'
import { Skeleton } from '../Skeleton'
import { Spinner } from '../Spinner'
import { Switch } from '../Switch'
import { Tabs } from '../Tabs'
import { Textarea } from '../Textarea'
import { Toast, ToastProvider, useToast } from '../Toast'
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

/** Shows notices through the shared provider, the same path every screen uses. */
function ToastTrigger({ label, message, tone }: { label: string; message: string; tone?: 'error' }) {
  const toast = useToast()
  return <Button onClick={() => toast(message, tone)}>{label}</Button>
}

export function Showcase() {
  const { t: tr } = useTranslation('common')
  const t = (key: string, options?: Record<string, string>) => tr(`showcase.${key}`, options)
  const [light, setLight] = useState(false)
  const [on, setOn] = useState(true)
  const [checked, setChecked] = useState(true)
  const [pinned, setPinned] = useState(true)
  const [region, setRegion] = useState('a')
  const [choice, setChoice] = useState('a')
  const [many, setMany] = useState('r-2')
  const [tab, setTab] = useState('overview')
  const [dialog, setDialog] = useState<'center' | 'drawer' | null>(null)
  const [picked, setPicked] = useState('')
  const [pinnedTool, setPinnedTool] = useState(false)
  const [still, setStill] = useState(false)
  const [round, setRound] = useState(0)
  const noop = () => undefined

  const regions = [
    { value: 'a', label: t('regionA') },
    { value: 'b', label: t('regionB') },
    { value: 'c', label: t('regionC') },
    { value: 'd', label: t('regionD'), disabled: true },
  ]
  // A long list: group headings with a count, a tag after each label, and the search field (more than 8 rows).
  const manyRegions = Array.from({ length: 12 }, (_, i) => ({
    value: `r-${i + 1}`,
    label: `${t('region')} ${i + 1}`,
    group: i < 5 ? t('on') : t('off'),
    after: <Badge tone={i < 5 ? 'success' : 'neutral'}>{i < 5 ? t('on') : t('off')}</Badge>,
  }))
  const tabs = [
    { id: 'overview', label: t('tabOverview') },
    { id: 'sources', label: t('tabSources') },
    { id: 'settings', label: t('tabSettings') },
    { id: 'archived', label: t('tabArchived'), disabled: true },
  ]
  const menuItems = [
    { key: 'rename', label: t('rename'), onSelect: () => setPicked('rename') },
    { key: 'delete', label: t('delete'), onSelect: () => setPicked('delete'), danger: true },
  ]
  // Rows with an icon, and one on/off row (menuitemcheckbox) that shows a mark while on.
  const toolItems = [
    { key: 'search', label: t('search'), icon: <Search size={15} aria-hidden="true" />, onSelect: () => setPicked('search') },
    { key: 'pin', label: t('pin'), icon: <Pin size={15} aria-hidden="true" />, checked: pinnedTool, onSelect: () => setPinnedTool(!pinnedTool) },
  ]

  return (
    <ToastProvider>
    <div className={still ? 'v84-workspace sai-showcase rm' : 'v84-workspace sai-showcase'} data-theme={light ? 'light' : 'dark'} data-testid="component-showcase">
      <header className="sai-showcase__head">
        <div>
          <h1>{t('title')}</h1>
          <p>{t('lead')}</p>
        </div>
        <label className="sai-showcase__theme">
          <Switch checked={light} onChange={setLight} data-testid="showcase-theme" />
          {t('lightTheme')}
        </label>
        <label className="sai-showcase__theme">
          <Switch checked={still} onChange={setStill} data-testid="showcase-still" />
          {t('reduceMotion')}
        </label>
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
        <Row label={t('primary')}>
          <IconButton variant="primary" label={t('send')}><ArrowUp size={16} aria-hidden="true" /></IconButton>
          <IconButton variant="primary" label={t('send')} disabled><ArrowUp size={16} aria-hidden="true" /></IconButton>
        </Row>
      </Section>

      <Section name="Link">
        <Row label={t('body')}>
          <Link href="#showcase">{t('learnMore')}</Link>
          <Link onClick={noop}>{t('learnMore')}</Link>
        </Row>
        <Row label={t('quiet')}><Link variant="quiet" href="#showcase">{t('learnMore')}</Link></Row>
        <Row label={t('plain')}><Link variant="plain" onClick={noop}><b>{t('regionA')}</b></Link></Row>
        <Row label={t('inText')}><span>{t('linkSentence')} <Link onClick={noop}>{t('learnMore')}</Link></span></Row>
      </Section>

      <Section name="Select">
        <Row label={t('default')}><Select value={region} options={regions} onChange={setRegion} label={t('region')} testId="showcase-select" /></Row>
        <Row label={t('disabled')}><Select value="a" options={regions} onChange={noop} label={t('region')} disabled /></Row>
        <Row label={t('search')}>
          <Select value={many} options={manyRegions} onChange={setMany} label={t('region')} search={{ label: t('search') }} emptyText={t('emptyTitle')} foot={t('lead')} testId="showcase-select-search" />
        </Row>
      </Section>

      <Section name="Menu">
        <Row label={t('default')}>
          <Menu label={t('more')} items={menuItems} testId="showcase-menu">{t('more')}</Menu>
          {picked && <Badge>{t(picked)}</Badge>}
        </Row>
        <Row label={t('iconOnly')}><Menu icon label={t('more')} items={menuItems}><MoreHorizontal size={16} aria-hidden="true" /></Menu></Row>
        <Row label={t('disabled')}><Menu label={t('more')} items={menuItems} disabled>{t('more')}</Menu></Row>
        <Row label={t('toggleItem')}><Menu icon label={t('more')} items={toolItems} testId="showcase-menu-tools"><Plus size={16} aria-hidden="true" /></Menu></Row>
        <Row label={t('disabledItem')}><Menu label={t('more')} items={[menuItems[0], { ...menuItems[1], disabled: true }]}>{t('more')}</Menu></Row>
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

      <Section name="Radio">
        <Row label={t('default')}>
          <div role="radiogroup" aria-label={t('region')} className="sai-showcase__samples">
            {regions.map((r) => (
              <label key={r.value} className="sai-showcase__theme">
                <Radio name="showcase-radio" checked={choice === r.value} onChange={() => setChoice(r.value)} disabled={r.disabled} />
                {r.label}
              </label>
            ))}
          </div>
        </Row>
      </Section>

      <Section name="Input">
        <Row label={t('text')}><Input aria-label={t('name')} placeholder={t('placeholder')} /></Row>
        <Row label={t('password')}><Input variant="password" aria-label={t('password')} defaultValue="sai-secret" /></Row>
        <Row label={t('search')}><Input variant="search" aria-label={t('search')} placeholder={t('search')} /></Row>
        <Row label={t('withIcon')}><Input variant="search" icon={<Search size={16} aria-hidden="true" />} aria-label={t('search')} placeholder={t('search')} /></Row>
        <Row label={t('number')}><Input variant="number" aria-label={t('number')} defaultValue={30000} min={1} step={1000} /></Row>
        <Row label={t('error')}><Input invalid aria-label={t('name')} defaultValue={t('placeholder')} /></Row>
        <Row label={t('readonly')}><Input readOnly aria-label={t('name')} defaultValue={t('regionA')} /></Row>
        <Row label={t('disabled')}><Input disabled aria-label={t('name')} defaultValue={t('regionA')} /></Row>
      </Section>

      <Section name="Textarea">
        <Row label={t('default')}><Textarea aria-label={t('notes')} placeholder={t('placeholder')} /></Row>
        <Row label={t('error')}><Textarea invalid aria-label={t('notes')} defaultValue={t('placeholder')} /></Row>
        <Row label={t('readonly')}><Textarea readOnly aria-label={t('notes')} defaultValue={t('cardPlain')} /></Row>
        <Row label={t('disabled')}><Textarea disabled aria-label={t('notes')} defaultValue={t('cardPlain')} /></Row>
        <Row label={t('bare')}><Card><Textarea bare rows={2} aria-label={t('notes')} placeholder={t('placeholder')} /></Card></Row>
      </Section>

      <Section name="Badge">
        <Row label={t('default')}>{TONES.map((tone) => <Badge key={tone} tone={tone}>{t(tone)}</Badge>)}</Row>
        <Row label={t('dashed')}><Badge dashed>{t('neutral')}</Badge></Row>
        <Row label={t('dot')}><Badge dot tone="accent">{t('on')}</Badge><Badge dot dashed>{t('dashed')}</Badge><Badge dot>{t('off')}</Badge></Row>
      </Section>

      <Section name="RowButton">
        <Row label={`${t('selected')} / ${t('default')}`}>
          <div className="sai-showcase__skeleton">
            <RowButton onClick={noop} aria-current="true">{t('regionA')}</RowButton>
            <RowButton onClick={noop}>{t('regionB')}</RowButton>
          </div>
        </Row>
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
            <Select value={region} options={regions} onChange={setRegion} label={t('region')} />
            <Menu label={t('more')} items={menuItems}>{t('more')}</Menu>
          </div>
        </Dialog>
      </Section>

      <Section name="Tooltip">
        <Row label={t('top')}><Tooltip label={t('tooltipText')}><Button>{t('tooltipTop')}</Button></Tooltip></Row>
        <Row label={t('bottom')}><Tooltip label={t('tooltipText')} side="bottom"><Button>{t('tooltipBottom')}</Button></Tooltip></Row>
        <Row label={t('tooltipWarm')}>
          {(['warmA', 'warmB', 'warmC'] as const).map((k) => <Tooltip key={k} label={t(k)}><Button>{t(k)}</Button></Tooltip>)}
        </Row>
      </Section>

      <Section name="Toast">
        <Row label={t('info')}><Toast>{t('toast')}</Toast></Row>
        <Row label={t('error')}><Toast tone="error">{t('toastError')}</Toast></Row>
        <Row label={tr('actions.closeNotice')}>
          <Toast key={round} onClose={() => setRound((r) => r + 1)} closeLabel={tr('actions.closeNotice')}>{t('toast')}</Toast>
          <Toast key={-round - 1} tone="error" onClose={() => setRound((r) => r + 1)} closeLabel={tr('actions.closeNotice')}>{t('toastError')}</Toast>
        </Row>
        <Row label={t('toastHint')}>
          <ToastTrigger label={t('toastShow')} message={t('toast')} />
          <ToastTrigger label={t('toastShowError')} message={t('toastError')} tone="error" />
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
    </div>
    </ToastProvider>
  )
}
