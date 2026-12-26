/**
 * @vitest-environment happy-dom
 */
import { readFileSync } from 'node:fs'
import { act, useState, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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
import { Radio } from './Radio'
import { RowButton } from './RowButton'
import { Select } from './Select'
import { Skeleton } from './Skeleton'
import { Spinner } from './Spinner'
import { Switch } from './Switch'
import { Tabs } from './Tabs'
import { Textarea } from './Textarea'
import { Toast } from './Toast'
import { TOOLTIP_DELAY_MS, TOOLTIP_WARM_MS, Tooltip } from './Tooltip'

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
    expect(el.tagName).toBe('BUTTON')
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
    expect(busy.disabled).toBe(false)
    expect(busy.getAttribute('aria-busy')).toBe('true')
    expect(busy.getAttribute('aria-disabled')).toBe('true')
    expect(busy.querySelector('.d-loading')?.getAttribute('aria-hidden')).toBe('true')
  })

  it('a busy submit button does not submit its form', () => {
    const onSubmit = vi.fn((e: { preventDefault: () => void }) => e.preventDefault())
    const host = draw(<form onSubmit={onSubmit}><Button type="submit" busy>Save</Button><Button type="submit">Go</Button></form>)
    const [busy, ready] = host.querySelectorAll('button')
    click(busy)
    expect(onSubmit).not.toHaveBeenCalled()
    click(ready)
    expect(onSubmit).toHaveBeenCalledTimes(1)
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
    key(trigger, 'ArrowDown')
    key(trigger, 'ArrowDown')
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

  // The list is width: max-content, so its rows can make it wider than the trigger (SAI-623).
  describe('a list sized by its rows, under a 200px trigger in a 1024px window', () => {
    let triggerLeft = 0
    let rows = 0
    const placed = () => {
      const pop = q('.sai-listbox__pop')
      return { left: pop.style.left, minWidth: pop.style.minWidth }
    }
    beforeEach(() => {
      expect(window.innerWidth).toBe(1024)
      vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
        const r = { top: 100, bottom: 136, left: triggerLeft, right: triggerLeft + 200, width: 200, height: 36, x: triggerLeft, y: 100 }
        return { ...r, toJSON: () => r } as DOMRect
      })
      vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(function (this: HTMLElement) {
        return this.classList.contains('sai-listbox__pop') ? Math.max(rows, parseFloat(this.style.minWidth) || 0) : 200
      })
    })
    afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

    it.each([
      ['grows rightward from the trigger when it fits there', 600, 300, { left: '600px', minWidth: '300px' }],
      ['ends at the trigger\'s right edge when it would leave the window on the right', 700, 500, { left: '400px', minWidth: '500px' }],
      ['is kept inside the window when neither edge has room', 100, 1100, { left: '8px', minWidth: '1008px' }],
    ])('%s', (_, left, width, expected) => {
      triggerLeft = left
      rows = width
      draw(<Harness />)
      click(q('[role=combobox]'))
      expect(placed()).toEqual(expected)
    })

    it('measures its current rows each time it opens', () => {
      triggerLeft = 100
      rows = 500
      draw(<Harness />)
      click(q('[role=combobox]'))
      expect(placed().minWidth).toBe('500px')
      click(q('[role=combobox]'))
      rows = 220
      click(q('[role=combobox]'))
      expect(placed().minWidth).toBe('220px')
    })

    it('moves when its rows grow while it is open', async () => {
      const resized: (() => void)[] = []
      vi.stubGlobal('ResizeObserver', class { constructor(cb: () => void) { resized.push(cb) } observe() {} disconnect() {} })
      triggerLeft = 700
      rows = 200
      draw(<Harness />)
      click(q('[role=combobox]'))
      expect(placed().left).toBe('700px')
      rows = 500
      await act(async () => {
        resized.forEach((cb) => cb())
        await new Promise((done) => setTimeout(done, 50))
      })
      expect(placed()).toEqual({ left: '400px', minWidth: '500px' })
    })
  })

  describe('a long list with groups, marks and a search field', () => {
    const MANY = Array.from({ length: 10 }, (_, i) => ({
      value: `m-${i}`, label: `Model ${i}`, group: i < 4 ? 'Ready' : 'Unchecked',
      before: <i data-mark={i} />, after: <Badge>{i < 4 ? 'ok' : 'new'}</Badge>,
    }))
    function Rich({ onChange = () => undefined, options = MANY }: { onChange?: (v: string) => void; options?: typeof MANY }) {
      const [value, setValue] = useState('m-1')
      return <Select value={value} options={options} label="Model" title={value} placeholder="Choose" search={{ label: 'Search models' }} emptyText="No match" foot="A note" onChange={(v) => { setValue(v); onChange(v) }} />
    }

    it('shows one heading per group with its count, and the marks in the rows and the trigger', () => {
      draw(<Rich />)
      const trigger = q('[role=combobox]')
      expect(trigger.getAttribute('title')).toBe('m-1')
      expect(trigger.querySelector('[data-mark="1"]')).not.toBeNull()
      expect(trigger.querySelector('.d-badge')?.textContent).toBe('ok')
      click(trigger)
      const groups = [...document.querySelectorAll('[role=listbox] [role=group]')]
      const name = (g: Element) => document.getElementById(g.getAttribute('aria-labelledby')!)!.textContent
      expect(groups.map(name)).toEqual(['Ready', 'Unchecked'])
      expect(groups.map((g) => g.querySelectorAll('[role=option]').length)).toEqual([4, 6])
      expect(groups.map((g) => g.querySelector('[aria-hidden]')!.textContent)).toEqual(['4', '6'])
      expect(document.querySelectorAll('[role=option]')).toHaveLength(10)
      expect(q('[role=option] .d-badge').textContent).toBe('ok')
      expect(q('.sai-listbox__foot').textContent).toBe('A note')
    })

    it('Enter that ends an input-method composition does not pick a row', () => {
      const onChange = vi.fn()
      draw(<Rich onChange={onChange} />)
      click(q('[role=combobox]'))
      const search = q<HTMLInputElement>('input[aria-label="Search models"]')
      key(search, 'ArrowDown', { isComposing: true })
      key(search, 'Enter', { isComposing: true })
      expect(onChange).not.toHaveBeenCalled()
      expect(document.querySelector('[role=listbox]')).not.toBeNull()
      key(search, 'ArrowDown')
      key(search, 'Enter')
      expect(onChange).toHaveBeenCalledWith('m-2')
    })

    it('the search field takes the focus, filters, and Enter picks the first match', () => {
      const onChange = vi.fn()
      draw(<Rich onChange={onChange} />)
      click(q('[role=combobox]'))
      const search = q<HTMLInputElement>('input[aria-label="Search models"]')
      expect(document.activeElement).toBe(search)
      // React listens for the native input event of a controlled field.
      act(() => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(search, 'model 7')
        search.dispatchEvent(new Event('input', { bubbles: true }))
      })
      expect([...document.querySelectorAll('[role=option]')].map((o) => o.querySelector('.sai-listbox__label')!.textContent)).toEqual(['Model 7'])
      expect(q('[role=group] [aria-hidden]').textContent).toBe('1')
      key(search, ' ')
      expect(onChange).not.toHaveBeenCalled()
      key(search, 'Enter')
      expect(onChange).toHaveBeenCalledWith('m-7')
      expect(document.querySelector('[role=listbox]')).toBeNull()
      expect(document.activeElement).toBe(q('[role=combobox]'))
    })

    it('says so when nothing matches, and Escape gives the focus back to the trigger', () => {
      draw(<Rich />)
      click(q('[role=combobox]'))
      const search = q<HTMLInputElement>('input[aria-label="Search models"]')
      act(() => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(search, 'zzz')
        search.dispatchEvent(new Event('input', { bubbles: true }))
      })
      expect(document.querySelectorAll('[role=option]')).toHaveLength(0)
      expect(q('.sai-listbox__empty').textContent).toBe('No match')
      key(search, 'Escape')
      expect(document.querySelector('[role=listbox]')).toBeNull()
      expect(document.activeElement).toBe(q('[role=combobox]'))
    })

    it('a short list has no search field, and the placeholder stands in for an unknown value', () => {
      draw(<Select value="gone" options={MANY.slice(0, 3)} label="Model" placeholder="Choose" search={{ label: 'Search models' }} onChange={() => undefined} />)
      expect(q('[role=combobox]').textContent).toBe('Choose')
      click(q('[role=combobox]'))
      expect(document.querySelector('input')).toBeNull()
    })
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
    key(document.activeElement!, 'ArrowDown')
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

  it('Escape inside a dialog closes only the menu', () => {
    const onClose = vi.fn()
    draw(<Dialog open title="T" closeLabel="Close" onClose={onClose}><Menu label="More" items={items(() => undefined)}>More</Menu></Dialog>)
    click(q('[aria-haspopup=menu]'))
    key(document.activeElement!, 'Escape')
    expect(document.querySelector('[role=menu]')).toBeNull()
    expect(onClose).not.toHaveBeenCalled()
    expect(document.querySelector('[role=dialog]')).not.toBeNull()
    expect(document.activeElement).toBe(q('[aria-haspopup=menu]'))
    key(document.activeElement!, 'Escape')
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('Tab from the open list closes it and goes on from the trigger', () => {
    draw(<><Menu label="More" items={items(() => undefined)}>More</Menu><button id="next">next</button></>)
    click(q('[aria-haspopup=menu]'))
    const item = document.activeElement!
    expect(item.getAttribute('role')).toBe('menuitem')
    let prevented = true
    act(() => {
      const tab = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true })
      item.dispatchEvent(tab)
      prevented = tab.defaultPrevented
    })
    expect(document.querySelector('[role=menu]')).toBeNull()
    expect(document.activeElement).toBe(q('[aria-haspopup=menu]'))
    expect(prevented).toBe(false)
  })

  it('a disabled item stays in the list, keeps the arrow keys, and does nothing when picked', () => {
    const onSelect = vi.fn()
    draw(<Menu label="More" items={[{ key: 'a', label: 'A', onSelect: () => undefined }, { key: 'b', label: 'B', onSelect, disabled: true }]}>More</Menu>)
    click(q('[aria-haspopup=menu]'))
    key(document.activeElement!, 'ArrowDown')
    const off = document.activeElement!
    expect(off.textContent).toBe('B')
    expect(off.getAttribute('aria-disabled')).toBe('true')
    click(off)
    expect(onSelect).not.toHaveBeenCalled()
    expect(document.querySelector('[role=menu]')).not.toBeNull()
  })

  it('does not open while disabled', () => {
    draw(<Menu label="More" items={items(() => undefined)} disabled>More</Menu>)
    click(q('[aria-haspopup=menu]'))
    expect(document.querySelector('[role=menu]')).toBeNull()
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

describe('Radio', () => {
  it('is a native radio that reports its choice, and does nothing while disabled', () => {
    const onA = vi.fn()
    const onB = vi.fn()
    const host = draw(<><Radio name="g" checked onChange={onA} /><Radio name="g" checked={false} onChange={onB} /><Radio name="g" checked={false} onChange={onB} disabled /></>)
    const [a, b, off] = host.querySelectorAll('input')
    expect([a.type, a.name, a.checked]).toEqual(['radio', 'g', true])
    click(b)
    expect(onB).toHaveBeenCalledTimes(1)
    click(off)
    expect(off.disabled).toBe(true)
    expect(onB).toHaveBeenCalledTimes(1)
    expect(onA).not.toHaveBeenCalled()
  })
})

describe('Menu with an on/off item', () => {
  it('reports the state with menuitemcheckbox, shows the mark only while on, and the arrows reach it', () => {
    const onSelect = vi.fn()
    const menu = (checked: boolean) => (
      <Menu label="Tools" items={[
        { key: 'file', label: 'File', icon: <i className="ic" />, onSelect: () => undefined },
        { key: 'mode', label: 'Mode', checked, onSelect },
      ]}>+</Menu>
    )
    draw(menu(false))
    key(q('[aria-haspopup=menu]'), 'ArrowDown')
    expect(q('[data-action=file] .ic')).toBeTruthy()
    key(document.activeElement!, 'ArrowDown')
    const mode = document.activeElement as HTMLElement
    expect(mode.getAttribute('role')).toBe('menuitemcheckbox')
    expect(mode.getAttribute('aria-checked')).toBe('false')
    expect(mode.querySelector('.sai-menu-check')).toBeNull()
    click(mode)
    expect(onSelect).toHaveBeenCalledTimes(1)
    act(() => root!.render(menu(true)))
    click(q('[aria-haspopup=menu]'))
    const on = q('[data-action=mode]')
    expect(on.getAttribute('aria-checked')).toBe('true')
    expect(on.querySelector('.sai-menu-check')).toBeTruthy()
  })
})

describe('Menu with an icon trigger', () => {
  it('draws a square button with no ground and keeps the name', () => {
    const host = draw(<Menu icon label="More" items={[{ key: 'a', label: 'A', onSelect: () => undefined }]}><i /></Menu>)
    const trigger = host.querySelector('button')!
    expect(trigger.className).toBe('d-btn d-btn-square d-btn-ghost')
    expect(trigger.getAttribute('aria-label')).toBe('More')
  })
})

describe('Button', () => {
  it('hands its ref to the button, so a screen can move the focus to it', () => {
    const ref = { current: null as HTMLButtonElement | null }
    const host = draw(<Button ref={ref}>x</Button>)
    expect(ref.current).toBe(host.querySelector('button'))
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

  it('textarea hands its ref on, so a screen can grow it with its text and move the focus to it', () => {
    const ref = { current: null as HTMLTextAreaElement | null }
    const host = draw(<Textarea bare ref={ref} aria-label="t" />)
    expect(ref.current).toBe(host.querySelector('textarea'))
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
    expect([...document.querySelectorAll<HTMLElement>('[role=tab]')].map((t) => t.tabIndex)).toEqual([0, -1, -1, -1])
  })

  it('arrows, Home and End select the next enabled tab and move the focus', () => {
    draw(<Harness />)
    // The keys go to the tab that has the focus, as they do on screen.
    const press = (k: string) => key(document.activeElement!, k)
    q('[role=tab]').focus()
    press('ArrowRight')
    expect(q('[role=tabpanel]').textContent).toBe('two')
    expect(document.activeElement?.textContent).toBe('Two')
    press('ArrowRight')
    expect(q('[role=tabpanel]').textContent).toBe('four')
    press('ArrowRight')
    expect(q('[role=tabpanel]').textContent).toBe('one')
    press('ArrowLeft')
    expect(q('[role=tabpanel]').textContent).toBe('four')
    press('Home')
    expect(q('[role=tabpanel]').textContent).toBe('one')
    press('End')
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
    q('#behind').focus()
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

  it('a dropdown inside it takes Escape first, and its list is drawn above the dialog', () => {
    const onClose = vi.fn()
    draw(<Dialog open title="T" closeLabel="Close" onClose={onClose}><Select value="a" options={OPTIONS} label="Region" onChange={() => undefined} /></Dialog>)
    click(q('[role=combobox]'))
    expect(q('[role=listbox]').closest('[role=dialog]')).toBeNull()
    key(q('[role=combobox]'), 'Escape')
    expect(document.querySelector('[role=listbox]')).toBeNull()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('the drawer variant is the same dialog on the side', () => {
    draw(<Dialog open variant="drawer" title="T" closeLabel="Close" onClose={() => undefined}>x</Dialog>)
    expect(q('[role=dialog]').className).toBe('sai-dialog-shell sai-dialog-shell--drawer')
  })
})

describe('Tooltip', () => {
  beforeEach(() => { vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'performance'] }) })
  afterEach(() => { vi.advanceTimersByTime(TOOLTIP_WARM_MS + 1); vi.useRealTimers() })

  it('shows on keyboard focus, describes the control, and Escape hides it', () => {
    draw(<Tooltip label="Opens the list"><button>Sources</button></Tooltip>)
    const control = q('button')
    expect(document.querySelector('[role=tooltip]')).toBeNull()
    act(() => control.focus())
    act(() => { vi.advanceTimersByTime(TOOLTIP_DELAY_MS) })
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
    act(() => { vi.advanceTimersByTime(TOOLTIP_DELAY_MS) })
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

describe('the engine class contract', () => {
  const noop = () => undefined
  const CASES: [string, ReactNode, string][] = [
    ['switch', <Switch key="switch" checked onChange={noop} />, '<button type="button" role="switch" aria-checked="true" class="d-toggle d-toggle-accent"></button>'],
    ['button primary', <Button key="button primary" variant="primary">x</Button>, '<button type="button" class="d-btn d-btn-primary">x</button>'],
    ['button secondary', <Button key="button secondary">x</Button>, '<button type="button" class="d-btn d-btn-secondary">x</button>'],
    ['button text', <Button key="button text" variant="text">x</Button>, '<button type="button" class="d-btn d-btn-ghost">x</button>'],
    ['button danger', <Button key="button danger" variant="danger">x</Button>, '<button type="button" class="d-btn d-btn-error">x</button>'],
    ['icon button', <IconButton key="icon button" label="More">x</IconButton>, '<button type="button" aria-label="More" class="d-btn d-btn-square d-btn-ghost">x</button>'],
    ['link', <Link key="link" href="#">x</Link>, '<a href="#" class="d-link d-link-hover d-link-primary">x</a>'],
    ['quiet link', <Link key="quiet link" variant="quiet" href="#">x</Link>, '<a href="#" class="d-link d-link-hover sai-link-quiet">x</a>'],
    ['checkbox', <Checkbox key="checkbox" checked onChange={noop} />, '<input type="checkbox" checked class="d-checkbox d-checkbox-primary">'],
    ['input', <Input key="input" />, '<input type="text" class="d-input">'],
    ['textarea', <Textarea key="textarea" />, '<textarea class="d-textarea"></textarea>'],
    ['badge', <Badge key="badge">x</Badge>, '<span class="d-badge d-badge-soft">x</span>'],
    ['badge accent', <Badge key="badge accent" tone="accent">x</Badge>, '<span class="d-badge d-badge-soft d-badge-primary">x</span>'],
    ['badge success', <Badge key="badge success" tone="success">x</Badge>, '<span class="d-badge d-badge-soft d-badge-success">x</span>'],
    ['badge warning', <Badge key="badge warning" tone="warning">x</Badge>, '<span class="d-badge d-badge-soft d-badge-warning">x</span>'],
    ['badge error', <Badge key="badge error" tone="error">x</Badge>, '<span class="d-badge d-badge-soft d-badge-error">x</span>'],
    ['dashed badge', <Badge key="dashed badge" dashed>x</Badge>, '<span class="d-badge d-badge-soft sai-badge-dashed">x</span>'],
    ['dot badge', <Badge key="dot badge" dot tone="accent" dashed>x</Badge>, '<span class="d-badge d-badge-soft d-badge-primary sai-badge-dashed sai-badge-dot">x</span>'],
    ['plain link', <Link key="plain link" variant="plain">x</Link>, '<button type="button" class="d-link d-link-hover sai-link-plain">x</button>'],
    ['row button', <RowButton key="row button">x</RowButton>, '<button type="button" class="sai-row">x</button>'],
    ['number input', <Input key="number input" variant="number" />, '<input type="number" class="d-input">'],
    ['input with an icon', <Input key="input with an icon" variant="search" icon={<i />} className="wide" aria-label="Find" />, '<label class="d-input wide"><i></i><input aria-label="Find" type="search"></label>'],
    ['card', <Card key="card">x</Card>, '<div class="d-card d-card-border sai-card">x</div>'],
    ['inset card', <Card key="inset card" variant="inset">x</Card>, '<div class="d-card d-card-border sai-card sai-card-inset">x</div>'],
    ['toast', <Toast key="toast">x</Toast>, '<div role="status" class="d-alert d-alert-soft sai-toast">x</div>'],
    ['error toast', <Toast key="error toast" tone="error">x</Toast>, '<div role="alert" class="d-alert d-alert-soft sai-toast d-alert-error">x</div>'],
    ['spinner', <Spinner key="spinner" label="Loading" />, '<span role="status" aria-label="Loading" class="d-loading d-loading-spinner d-loading-md"></span>'],
    ['small spinner', <Spinner key="small spinner" size="sm" label="Loading" />, '<span role="status" aria-label="Loading" class="d-loading d-loading-spinner d-loading-sm"></span>'],
    ['skeleton', <Skeleton key="skeleton" />, '<span aria-hidden="true" class="d-skeleton"></span>'],
    ['empty state', <EmptyState key="empty state" title="t" />, '<div class="sai-empty"><p class="sai-empty__title">t</p></div>'],
    ['primary icon button', <IconButton key="primary icon button" variant="primary" label="Send">x</IconButton>, '<button type="button" aria-label="Send" class="d-btn d-btn-square d-btn-primary">x</button>'],
    ['bare textarea', <Textarea key="bare textarea" bare />, '<textarea class="d-textarea sai-textarea-bare"></textarea>'],
    ['radio', <Radio key="radio" checked onChange={noop} />, '<input type="radio" checked class="d-radio d-radio-primary">'],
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
    engine.innerHTML = '<div class="sai-pop sai-listbox__pop"><ul class="d-menu" role="listbox"><li role="none"><button type="button" role="option" class="d-menu-focus d-menu-active"><span class="sai-listbox__label">A</span></button></li><li role="none"><button type="button" role="option"><span class="sai-listbox__label">B</span></button></li></ul></div>'
    expect(classes(engine.firstElementChild!)).toEqual(classes(q('.sai-pop')))
    expect([...q('[role=combobox]').classList].sort()).toEqual(['d-btn', 'd-btn-secondary', 'sai-listbox__trigger'])
  })

  it('every shared class list in an engine HTML string is the class list of a React component', () => {
    const allowed = new Set(CASES.map(([, node]) => {
      const el = draw(node).firstElementChild!
      act(() => root?.unmount())
      return [...el.classList].sort().join(' ')
    }))
    const files = ['../features/v84/replica/engine.js', '../features/v84/replica/orb.ts', '../features/v84/replica/markup.ts', '../features/v84/letter.ts', '../features/v84/SaiWorkspace.tsx']
    const found = files.flatMap((f) => [...readFileSync(new URL(f, import.meta.url), 'utf8').matchAll(/class=\\?"([^"\\]*\bd-[^"\\]*)\\?"/g)].map((m) => m[1]))
    const lists = found.filter((c) => !c.includes('${')).map((c) => c.split(/\s+/).sort().join(' '))
    expect(lists.length).toBeGreaterThan(20)
    expect(lists.filter((c) => !allowed.has(c))).toEqual([])
    expect(found.filter((c) => c.includes('${'))).toEqual([])
  })

  it('tabs', () => {
    const host = draw(<Tabs tabs={[{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }]} value="a" onChange={noop} label="L" />)
    const engine = document.createElement('div')
    engine.innerHTML = '<div role="tablist" class="d-tabs d-tabs-border"><button type="button" role="tab" aria-selected="true" class="d-tab">A</button><button type="button" role="tab" aria-selected="false" class="d-tab">B</button></div>'
    expect(classes(engine.firstElementChild!)).toEqual(classes(host.querySelector('[role=tablist]')!))
  })
})
