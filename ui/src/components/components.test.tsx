/**
 * @vitest-environment happy-dom
 *
 * The shared controls: keyboard operation, ARIA and the disabled state of each one, and the class contract with
 * the 星圖 engine (an HTML string with the shared classes carries the same class list as the React component).
 */
import { act, useState, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Badge } from './Badge'
import { Button } from './Button'
import { Card } from './Card'
import { Checkbox } from './Checkbox'
import { Dialog } from './Dialog'
import { EmptyState } from './EmptyState'
import { IconButton } from './IconButton'
import { Input } from './Input'
import { Link } from './Link'
import { Menu } from './Menu'
import { Select } from './Select'
import { Skeleton } from './Skeleton'
import { Spinner } from './Spinner'
import { Switch } from './Switch'
import { Tabs } from './Tabs'
import { Textarea } from './Textarea'
import { Toast } from './Toast'
import { Tooltip } from './Tooltip'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null

function draw(node: ReactNode) {
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(node))
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ''
})

const key = (el: Element, k: string, init: KeyboardEventInit = {}) =>
  act(() => { el.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true, ...init })) })
const click = (el: Element) => act(() => { (el as HTMLElement).click() })
const q = <T extends HTMLElement = HTMLElement>(sel: string) => document.querySelector<T>(sel)!
const OPTIONS = [{ value: 'a', label: 'A' }, { value: 'b', label: 'B' }, { value: 'c', label: 'C', disabled: true }, { value: 'd', label: 'D' }]

describe('Switch', () => {
  it('is a button with role switch that reports and flips its state', () => {
    const onChange = vi.fn()
    draw(<Switch checked={false} onChange={onChange} label="Notify" />)
    const el = q<HTMLButtonElement>('[role=switch]')
    expect(el.tagName).toBe('BUTTON') // a native button: Space and Enter press it, Tab reaches it
    expect(el.type).toBe('button')
    expect(el.getAttribute('aria-checked')).toBe('false')
    expect(el.getAttribute('aria-label')).toBe('Notify')
    click(el)
    expect(onChange).toHaveBeenCalledWith(true)
  })

  it('does nothing while disabled', () => {
    const onChange = vi.fn()
    draw(<Switch checked onChange={onChange} disabled />)
    click(q('[role=switch]'))
    expect(q<HTMLButtonElement>('[role=switch]').disabled).toBe(true)
    expect(onChange).not.toHaveBeenCalled()
  })
})

describe('Button', () => {
  it('is a native button that never submits a form by accident', () => {
    const onClick = vi.fn()
    draw(<Button variant="primary" onClick={onClick}>Save</Button>)
    expect(q<HTMLButtonElement>('button').type).toBe('button')
    click(q('button'))
    expect(onClick).toHaveBeenCalledTimes(1)
  })

  it('ignores presses while disabled or busy, and says it is busy', () => {
    const onClick = vi.fn()
    const host = draw(<><Button disabled onClick={onClick}>A</Button><Button busy onClick={onClick}>B</Button></>)
    const [off, busy] = host.querySelectorAll('button')
    click(off)
    click(busy)
    expect(onClick).not.toHaveBeenCalled()
    expect(off.disabled).toBe(true)
    expect(busy.disabled).toBe(false) // stays focusable, so the focus does not jump while it works
    expect(busy.getAttribute('aria-busy')).toBe('true')
    expect(busy.getAttribute('aria-disabled')).toBe('true')
    expect(busy.querySelector('.d-loading')?.getAttribute('aria-hidden')).toBe('true')
  })
})

describe('IconButton', () => {
  it('always has a name, and a toggle reports aria-pressed', () => {
    const host = draw(<><IconButton label="More">…</IconButton><IconButton label="Pin" pressed>p</IconButton><IconButton label="Off" disabled>x</IconButton></>)
    const [plain, toggle, off] = host.querySelectorAll('button')
    expect(plain.getAttribute('aria-label')).toBe('More')
    expect(plain.hasAttribute('aria-pressed')).toBe(false)
    expect(toggle.getAttribute('aria-pressed')).toBe('true')
    expect(off.disabled).toBe(true)
  })
})

describe('Link', () => {
  it('is an <a> with href, and a button without', () => {
    const onClick = vi.fn()
    const host = draw(<><Link href="/x">Go</Link><Link onClick={onClick}>Do</Link><Link onClick={onClick} disabled>No</Link></>)
    expect(host.querySelector('a')!.getAttribute('href')).toBe('/x')
    const [action, off] = host.querySelectorAll('button')
    expect(action.type).toBe('button')
    click(action)
    click(off)
    expect(onClick).toHaveBeenCalledTimes(1)
  })
})

describe('Select', () => {
  function Harness({ disabled = false, onChange = () => undefined }: { disabled?: boolean; onChange?: (v: string) => void }) {
    const [value, setValue] = useState('a')
    return <Select value={value} options={OPTIONS} label="Region" disabled={disabled} onChange={(v) => { setValue(v); onChange(v) }} />
  }

  it('opens, moves past a disabled row and picks with the keyboard', () => {
    const onChange = vi.fn()
    draw(<Harness onChange={onChange} />)
    const trigger = q('[role=combobox]')
    expect(trigger.getAttribute('aria-haspopup')).toBe('listbox')
    expect(trigger.getAttribute('aria-expanded')).toBe('false')
    key(trigger, 'ArrowDown')
    expect(trigger.getAttribute('aria-expanded')).toBe('true')
    const list = q('[role=listbox]')
    expect(trigger.getAttribute('aria-controls')).toBe(list.id)
    expect(list.getAttribute('aria-label')).toBe('Region')
    expect(q('[role=option][aria-selected=true]').textContent).toBe('A')
    expect(q('[role=option][aria-disabled=true]').textContent).toBe('C')
    key(trigger, 'ArrowDown') // B
    key(trigger, 'ArrowDown') // skips C (disabled) and lands on D
    expect(q(`#${CSS.escape(trigger.getAttribute('aria-activedescendant')!)}`).textContent).toBe('D')
    key(trigger, 'Enter')
    expect(onChange).toHaveBeenCalledWith('d')
    expect(trigger.getAttribute('aria-expanded')).toBe('false')
  })

  it('closes on Escape without a change', () => {
    const onChange = vi.fn()
    draw(<Harness onChange={onChange} />)
    key(q('[role=combobox]'), 'Enter')
    key(q('[role=combobox]'), 'ArrowDown')
    key(q('[role=combobox]'), 'Escape')
    expect(document.querySelector('[role=listbox]')).toBeNull()
    expect(onChange).not.toHaveBeenCalled()
  })

  it('does not open while disabled', () => {
    draw(<Harness disabled />)
    const trigger = q<HTMLButtonElement>('[role=combobox]')
    expect(trigger.disabled).toBe(true)
    key(trigger, 'ArrowDown')
    click(trigger)
    expect(document.querySelector('[role=listbox]')).toBeNull()
  })

  it('keeps the listbox > option tree when rows sit in <li>', () => {
    draw(<Harness />)
    click(q('[role=combobox]'))
    expect([...q('[role=listbox]').children].every((li) => li.getAttribute('role') === 'none' && li.firstElementChild?.getAttribute('role') === 'option')).toBe(true)
  })
})

describe('Menu', () => {
  const items = (onSelect: (k: string) => void) => [
    { key: 'rename', label: 'Rename', onSelect: () => onSelect('rename') },
    { key: 'delete', label: 'Delete', onSelect: () => onSelect('delete'), danger: true },
  ]

  it('opens on ArrowDown, moves with the arrows and runs the item', () => {
    const onSelect = vi.fn()
    draw(<Menu label="More" items={items(onSelect)}>More</Menu>)
    const trigger = q('[aria-haspopup=menu]')
    expect(trigger.getAttribute('aria-expanded')).toBe('false')
    key(trigger, 'ArrowDown')
    expect(trigger.getAttribute('aria-expanded')).toBe('true')
    expect(q('[role=menu]').getAttribute('aria-label')).toBe('More')
    expect((document.activeElement as HTMLElement).dataset.action).toBe('rename')
    key(document.activeElement!, 'ArrowDown')
    expect((document.activeElement as HTMLElement).dataset.action).toBe('delete')
    key(document.activeElement!, 'ArrowDown') // wraps
    expect((document.activeElement as HTMLElement).dataset.action).toBe('rename')
    key(document.activeElement!, 'End')
    click(document.activeElement!)
    expect(onSelect).toHaveBeenCalledWith('delete')
    expect(document.querySelector('[role=menu]')).toBeNull()
  })

  it('Escape closes it and gives the focus back to the trigger', () => {
    draw(<Menu label="More" items={items(() => undefined)}>More</Menu>)
    click(q('[aria-haspopup=menu]'))
    key(document.activeElement!, 'Escape')
    expect(document.querySelector('[role=menu]')).toBeNull()
    expect(document.activeElement).toBe(q('[aria-haspopup=menu]'))
  })

  it('does not open while disabled', () => {
    draw(<Menu label="More" items={items(() => undefined)} disabled>More</Menu>)
    click(q('[aria-haspopup=menu]'))
    expect(document.querySelector('[role=menu]')).toBeNull()
  })

  it('draws a screen-styled list in place, as before the shared look', () => {
    const host = draw(<Menu label="More" items={items(() => undefined)} className="wrap" triggerClass="t" menuClass="own-list">More</Menu>)
    click(q('[aria-haspopup=menu]'))
    const list = host.querySelector('.wrap > .own-list')!
    expect(list.getAttribute('role')).toBe('menu')
    expect([...list.children].map((c) => c.className)).toEqual(['', 'is-danger'])
  })
})

describe('Checkbox', () => {
  it('is a native checkbox that reports the new state and shows the mixed mark', () => {
    const onChange = vi.fn()
    const host = draw(<><Checkbox checked={false} onChange={onChange} label="All" /><Checkbox checked={false} indeterminate onChange={onChange} label="Some" /></>)
    const [plain, mixed] = host.querySelectorAll('input')
    expect(plain.type).toBe('checkbox')
    expect(plain.getAttribute('aria-label')).toBe('All')
    expect(mixed.indeterminate).toBe(true)
    click(plain)
    expect(onChange).toHaveBeenCalledWith(true)
  })

  it('does nothing while disabled', () => {
    const onChange = vi.fn()
    draw(<Checkbox checked onChange={onChange} disabled />)
    click(q('input'))
    expect(q<HTMLInputElement>('input').disabled).toBe(true)
    expect(onChange).not.toHaveBeenCalled()
  })
})

describe('Input and Textarea', () => {
  it('map the variant to the input type and mark an error with aria-invalid', () => {
    const host = draw(<><Input aria-label="n" /><Input variant="password" aria-label="p" /><Input variant="search" invalid aria-label="s" /><Input readOnly disabled aria-label="r" /></>)
    const [text, password, search, off] = host.querySelectorAll('input')
    expect([text.type, password.type, search.type]).toEqual(['text', 'password', 'search'])
    expect(text.hasAttribute('aria-invalid')).toBe(false)
    expect(search.getAttribute('aria-invalid')).toBe('true')
    expect(off.disabled && off.readOnly).toBe(true)
  })

  it('textarea: the same error and disabled marks', () => {
    const host = draw(<><Textarea invalid aria-label="a" /><Textarea disabled aria-label="b" /></>)
    const [bad, off] = host.querySelectorAll('textarea')
    expect(bad.getAttribute('aria-invalid')).toBe('true')
    expect(off.disabled).toBe(true)
  })
})

describe('Tabs', () => {
  const TABS = [{ id: 'one', label: 'One' }, { id: 'two', label: 'Two' }, { id: 'off', label: 'Off', disabled: true }, { id: 'four', label: 'Four' }]
  function Harness() {
    const [value, setValue] = useState('one')
    return <Tabs tabs={TABS} value={value} onChange={setValue} label="Sections">{value}</Tabs>
  }

  it('ties the strip, the selected tab and the panel together', () => {
    draw(<Harness />)
    expect(q('[role=tablist]').getAttribute('aria-label')).toBe('Sections')
    const selected = q('[role=tab][aria-selected=true]')
    const panel = q('[role=tabpanel]')
    expect(selected.getAttribute('aria-controls')).toBe(panel.id)
    expect(panel.getAttribute('aria-labelledby')).toBe(selected.id)
    // One tab stop: the selected tab.
    expect([...document.querySelectorAll<HTMLElement>('[role=tab]')].map((t) => t.tabIndex)).toEqual([0, -1, -1, -1])
  })

  it('arrows, Home and End select the next enabled tab and move the focus', () => {
    draw(<Harness />)
    const strip = q('[role=tablist]')
    key(strip, 'ArrowRight')
    expect(q('[role=tabpanel]').textContent).toBe('two')
    expect(document.activeElement?.textContent).toBe('Two')
    key(strip, 'ArrowRight') // skips the disabled tab
    expect(q('[role=tabpanel]').textContent).toBe('four')
    key(strip, 'ArrowRight') // wraps
    expect(q('[role=tabpanel]').textContent).toBe('one')
    key(strip, 'ArrowLeft')
    expect(q('[role=tabpanel]').textContent).toBe('four')
    key(strip, 'Home')
    expect(q('[role=tabpanel]').textContent).toBe('one')
    key(strip, 'End')
    expect(q('[role=tabpanel]').textContent).toBe('four')
  })

  it('a disabled tab cannot be selected', () => {
    draw(<Harness />)
    const off = [...document.querySelectorAll<HTMLButtonElement>('[role=tab]')][2]
    expect(off.disabled).toBe(true)
    click(off)
    expect(q('[role=tabpanel]').textContent).toBe('one')
  })
})

describe('Dialog', () => {
  function Harness({ onClose = () => undefined }: { onClose?: () => void }) {
    const [open, setOpen] = useState(false)
    return (
      <>
        <button id="opener" onClick={() => setOpen(true)}>open</button>
        <button id="behind">behind</button>
        <Dialog open={open} title="Rename" closeLabel="Close" onClose={() => { setOpen(false); onClose() }} footer={<Button>Save</Button>}>
          <Input aria-label="Name" />
        </Dialog>
      </>
    )
  }
  const openIt = () => { q('#opener').focus(); click(q('#opener')) }

  it('is a named modal and takes the focus into its body', () => {
    draw(<Harness />)
    expect(document.querySelector('[role=dialog]')).toBeNull()
    openIt()
    const dialog = q('[role=dialog]')
    expect(dialog.getAttribute('aria-modal')).toBe('true')
    expect(document.getElementById(dialog.getAttribute('aria-labelledby')!)?.textContent).toBe('Rename')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Name')
    expect(q('[role=dialog] [aria-label=Close]').tagName).toBe('BUTTON')
  })

  it('keeps Tab inside: it wraps at both ends and comes back from outside', () => {
    draw(<Harness />)
    openIt()
    const inside = [...q('[role=dialog]').querySelectorAll<HTMLElement>('button, input')]
    const [first, last] = [inside[0], inside[inside.length - 1]]
    last.focus()
    key(last, 'Tab')
    expect(document.activeElement).toBe(first)
    key(first, 'Tab', { shiftKey: true })
    expect(document.activeElement).toBe(last)
    q('#behind').focus() // e.g. after a press on the panel's empty space
    key(document.activeElement!, 'Tab')
    expect(document.activeElement).toBe(first)
  })

  it('Escape closes it and the focus returns to the opener', () => {
    const onClose = vi.fn()
    draw(<Harness onClose={onClose} />)
    openIt()
    key(document.activeElement!, 'Escape')
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(document.querySelector('[role=dialog]')).toBeNull()
    expect(document.activeElement).toBe(q('#opener'))
  })

  it('a press on the backdrop closes it; a press on the panel does not', () => {
    draw(<Harness />)
    openIt()
    const down = (el: Element) => act(() => { el.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })) })
    down(q('[role=dialog]'))
    expect(document.querySelector('[role=dialog]')).not.toBeNull()
    down(q('.sai-dialog-shell__backdrop'))
    expect(document.querySelector('[role=dialog]')).toBeNull()
  })

  it('the drawer variant is the same dialog on the side', () => {
    draw(<Dialog open variant="drawer" title="T" closeLabel="Close" onClose={() => undefined}>x</Dialog>)
    expect(q('[role=dialog]').className).toBe('sai-dialog-shell sai-dialog-shell--drawer')
  })
})

describe('Tooltip', () => {
  it('shows on keyboard focus, describes the control, and Escape hides it', () => {
    draw(<Tooltip label="Opens the list"><button>Sources</button></Tooltip>)
    const control = q('button')
    expect(document.querySelector('[role=tooltip]')).toBeNull()
    act(() => control.focus())
    const tip = q('[role=tooltip]')
    expect(tip.textContent).toBe('Opens the list')
    expect(control.getAttribute('aria-describedby')).toBe(tip.id)
    key(control, 'Escape')
    expect(document.querySelector('[role=tooltip]')).toBeNull()
    expect(control.hasAttribute('aria-describedby')).toBe(false)
  })

  it('shows on hover and hides when the pointer leaves', () => {
    draw(<Tooltip label="Hint"><button>x</button></Tooltip>)
    const anchor = q('.sai-tooltip-anchor')
    // React reads mouseenter / mouseleave from mouseover / mouseout.
    act(() => { anchor.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })) })
    expect(document.querySelector('[role=tooltip]')).not.toBeNull()
    act(() => { anchor.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: document.body })) })
    expect(document.querySelector('[role=tooltip]')).toBeNull()
  })
})

describe('the controls with no interaction', () => {
  it('Toast: an error is an alert, the rest are a status', () => {
    const host = draw(<><Toast>Saved</Toast><Toast tone="error">Failed</Toast></>)
    expect([...host.children].map((c) => c.getAttribute('role'))).toEqual(['status', 'alert'])
  })

  it('Spinner has a name; Skeleton is hidden from assistive tech', () => {
    const host = draw(<><Spinner label="Loading" /><Skeleton width={80} /></>)
    expect(host.querySelector('[role=status]')!.getAttribute('aria-label')).toBe('Loading')
    expect(host.querySelector('.d-skeleton')!.getAttribute('aria-hidden')).toBe('true')
  })

  it('Badge, Card and EmptyState are plain content', () => {
    const host = draw(<><Badge tone="success">ok</Badge><Card>c</Card><EmptyState title="Nothing" action={<Button>Add</Button>}>Add one.</EmptyState></>)
    expect(host.querySelector('.d-badge')!.hasAttribute('role')).toBe(false)
    expect(host.querySelector('.d-card')!.hasAttribute('tabindex')).toBe(false)
    expect(host.querySelector('.sai-empty__title')!.textContent).toBe('Nothing')
    expect(host.querySelector('.sai-empty button')!.textContent).toBe('Add')
  })
})

/**
 * The 星圖 engine builds HTML strings and cannot use React components. Each string here is what the engine writes;
 * its class list must be the one the React component renders, so the two look the same.
 */
describe('the engine class contract', () => {
  const noop = () => undefined
  const CASES: [string, ReactNode, string][] = [
    ['switch', <Switch checked onChange={noop} />, '<button type="button" role="switch" aria-checked="true" class="d-toggle d-toggle-accent"></button>'],
    ['button primary', <Button variant="primary">x</Button>, '<button type="button" class="d-btn d-btn-primary">x</button>'],
    ['button secondary', <Button>x</Button>, '<button type="button" class="d-btn d-btn-secondary">x</button>'],
    ['button text', <Button variant="text">x</Button>, '<button type="button" class="d-btn d-btn-ghost">x</button>'],
    ['button danger', <Button variant="danger">x</Button>, '<button type="button" class="d-btn d-btn-error">x</button>'],
    ['icon button', <IconButton label="More">x</IconButton>, '<button type="button" aria-label="More" class="d-btn d-btn-square d-btn-ghost">x</button>'],
    ['link', <Link href="#">x</Link>, '<a href="#" class="d-link d-link-primary">x</a>'],
    ['quiet link', <Link variant="quiet" href="#">x</Link>, '<a href="#" class="d-link sai-link-quiet">x</a>'],
    ['checkbox', <Checkbox checked onChange={noop} />, '<input type="checkbox" checked class="d-checkbox d-checkbox-primary">'],
    ['input', <Input />, '<input type="text" class="d-input">'],
    ['textarea', <Textarea />, '<textarea class="d-textarea"></textarea>'],
    ['badge', <Badge>x</Badge>, '<span class="d-badge d-badge-soft">x</span>'],
    ['badge accent', <Badge tone="accent">x</Badge>, '<span class="d-badge d-badge-soft d-badge-primary">x</span>'],
    ['badge success', <Badge tone="success">x</Badge>, '<span class="d-badge d-badge-soft d-badge-success">x</span>'],
    ['badge warning', <Badge tone="warning">x</Badge>, '<span class="d-badge d-badge-soft d-badge-warning">x</span>'],
    ['badge error', <Badge tone="error">x</Badge>, '<span class="d-badge d-badge-soft d-badge-error">x</span>'],
    ['card', <Card>x</Card>, '<div class="d-card d-card-border sai-card">x</div>'],
    ['inset card', <Card variant="inset">x</Card>, '<div class="d-card d-card-border sai-card sai-card-inset">x</div>'],
    ['toast', <Toast>x</Toast>, '<div role="status" class="d-alert d-alert-soft sai-toast">x</div>'],
    ['error toast', <Toast tone="error">x</Toast>, '<div role="alert" class="d-alert d-alert-soft sai-toast d-alert-error">x</div>'],
    ['spinner', <Spinner label="Loading" />, '<span role="status" aria-label="Loading" class="d-loading d-loading-spinner d-loading-md"></span>'],
    ['small spinner', <Spinner size="sm" label="Loading" />, '<span role="status" aria-label="Loading" class="d-loading d-loading-spinner d-loading-sm"></span>'],
    ['skeleton', <Skeleton />, '<span aria-hidden="true" class="d-skeleton"></span>'],
    ['empty state', <EmptyState title="t" />, '<div class="sai-empty"><p class="sai-empty__title">t</p></div>'],
  ]
  const classes = (el: Element) => [el, ...el.querySelectorAll('*')].map((e) => `${e.tagName} ${[...e.classList].sort().join(' ')}`)

  it.each(CASES)('%s', (_name, node, html) => {
    const react = draw(node)
    const engine = document.createElement('div')
    engine.innerHTML = html
    expect(classes(engine.firstElementChild!)).toEqual(classes(react.firstElementChild!))
  })

  it('an open dropdown list and a menu', () => {
    draw(<Select value="a" options={[{ value: 'a', label: 'A' }, { value: 'b', label: 'B' }]} onChange={noop} label="L" />)
    click(q('[role=combobox]'))
    const engine = document.createElement('div')
    engine.innerHTML = '<div class="sai-pop sai-listbox__pop"><ul class="d-menu" role="listbox"><li role="none"><div role="option" class="d-menu-focus d-menu-active"><span>A</span></div></li><li role="none"><div role="option"><span>B</span></div></li></ul></div>'
    expect(classes(engine.firstElementChild!)).toEqual(classes(q('.sai-pop')))
    expect([...q('[role=combobox]').classList].sort()).toEqual(['d-btn', 'd-btn-secondary', 'sai-listbox__trigger'])
  })

  it('tabs', () => {
    const host = draw(<Tabs tabs={[{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }]} value="a" onChange={noop} label="L" />)
    const engine = document.createElement('div')
    engine.innerHTML = '<div role="tablist" class="d-tabs d-tabs-border"><button type="button" role="tab" aria-selected="true" class="d-tab">A</button><button type="button" role="tab" aria-selected="false" class="d-tab">B</button></div>'
    expect(classes(engine.firstElementChild!)).toEqual(classes(host.querySelector('[role=tablist]')!))
  })
})
