/**
 * @vitest-environment happy-dom
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import { Editor } from '@tiptap/core'
import { MarkdownEditor } from './MarkdownEditor'
import { BLOCKS, noteExtensions } from './noteMarkdown'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const SRC = join(__dirname, '..', '..', '..')

const ALL_BLOCKS = [
  '# 個性', '', '## 最喜歡的電影', '', '### 小標', '', '- 花樣年華', '- 千與千尋', '',
  '1. 第一', '2. 第二', '', '- [ ] 待辦', '- [x] 完成', '', '> 引用一句話', '', '---', '',
  '**粗體**與*斜體*的中文段落。',
].join('\n')

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'generated' ? [] : sourceFiles(path)
    return /\.(ts|tsx|js|jsx)$/.test(name) ? [path] : []
  })
}

function markdownRoundTrip(markdown: string): string {
  const editor = new Editor({ extensions: noteExtensions(), content: markdown, contentType: 'markdown' })
  const out = editor.getMarkdown()
  editor.destroy()
  return out
}

describe('MarkdownEditor', () => {
  it('gives back every block type and Chinese text unchanged', () => {
    expect(markdownRoundTrip(ALL_BLOCKS)).toBe(ALL_BLOCKS)
  })

  it.each([
    ['heading 1', '# 個性'],
    ['heading 2', '## 信仰'],
    ['heading 3', '### 信念'],
    ['bulleted list', '- 一\n- 二'],
    ['numbered list', '1. 一\n2. 二'],
    ['to-do', '- [ ] 還沒做\n- [x] 做完了'],
    ['quote', '> 自己寫的頁面不全然正確'],
    ['divider', '前\n\n---\n\n後'],
    ['bold and italic', '**想顯化的事**和*目標*'],
    ['empty', ''],
  ])('round-trips %s', (_name, md) => {
    expect(markdownRoundTrip(md)).toBe(md)
  })

  it.each([
    ['#', '\\# 不是標題'],
    ['##', '\\## 也不是'],
    ['1.', '1\\. 不是清單'],
    ['1)', '10\\) 也不是'],
    ['-', '\\- 不是項目'],
    ['- [ ]', '\\- \\[ \\] 不是待辦'],
    ['*', '\\* 不是項目'],
    ['+', '\\+ 不是項目'],
    ['>', '&gt; 不是引用'],
    ['---', '\\---'],
    ['a line after a hard break', '前一行  \n\\# 後一行'],
    ['inside a list item', '- \\# 項目'],
  ])('keeps a paragraph starting with %s a paragraph', (_marker, md) => {
    expect(markdownRoundTrip(md)).toBe(md)
    expect(markdownRoundTrip(markdownRoundTrip(md))).toBe(md)
  })

  it('keeps Tiptap inside the note editor files', { timeout: 60_000 }, () => {
    const users = sourceFiles(SRC)
      .filter((f) => !f.endsWith('.test.tsx') && !f.endsWith('.test.ts'))
      .filter((f) => readFileSync(f, 'utf8').includes('@tiptap'))
      .map((f) => relative(SRC, f).replaceAll('\\', '/'))
    expect(users.sort()).toEqual(['features/sai-home/self/MarkdownEditor.tsx', 'features/sai-home/self/noteMarkdown.ts'])
  })

  it('uses MIT Tiptap packages only (no Tiptap Pro)', () => {
    const pkg = JSON.parse(readFileSync(join(SRC, '..', 'package.json'), 'utf8')) as { dependencies: Record<string, string> }
    const tiptap = Object.keys(pkg.dependencies).filter((n) => n.startsWith('@tiptap'))
    expect(tiptap.length).toBeGreaterThan(0)
    for (const name of tiptap) {
      const meta = JSON.parse(readFileSync(join(SRC, '..', 'node_modules', name, 'package.json'), 'utf8')) as { license: string }
      expect(`${name} ${meta.license}`).toBe(`${name} MIT`)
    }
    expect(tiptap.some((n) => n.includes('pro'))).toBe(false)
  })
})

describe('MarkdownEditor with a new value from outside', () => {
  async function mount(value: string) {
    const host = document.createElement('div')
    const outside = document.createElement('button')
    document.body.append(host, outside)
    outside.focus()
    const root = createRoot(host)
    const onChange = vi.fn()
    const render = (v: string, focusEnd = 0) => act(async () => { root.render(<MarkdownEditor value={v} onChange={onChange} focusEnd={focusEnd} />) })
    await render(value)
    const prose = () => host.querySelector('.ProseMirror') as HTMLElement
    const cleanup = async () => { await act(async () => { root.unmount() }); host.remove(); outside.remove() }
    return { render, onChange, prose, outside, cleanup }
  }

  it('shows the other window version without reporting a change or taking focus', async () => {
    const m = await mount('mine')
    await m.render('## 另一個視窗')
    expect(m.prose().querySelector('h2')?.textContent).toBe('另一個視窗')
    expect(m.onChange).not.toHaveBeenCalled()
    expect(document.activeElement).toBe(m.outside)
    await m.cleanup()
  })

  it('after a suggested heading, adds an empty line under it and puts the cursor there', async () => {
    const m = await mount('')
    await m.render('## 最喜歡的電影', 1)
    expect(m.prose().lastElementChild?.tagName).toBe('P')
    expect(m.prose().contains(document.activeElement)).toBe(true)
    await m.cleanup()
  })
})

describe('MarkdownEditor slash menu', () => {
  async function mount() {
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MarkdownEditor value="" onChange={vi.fn()} />) })
    const prose = host.querySelector('.ProseMirror') as HTMLElement & { editor: Editor }
    const slash = () => act(async () => { prose.editor.chain().focus().insertContent('/').run() })
    const options = () => [...host.querySelectorAll('[role="option"]')] as HTMLElement[]
    const pick = (i: number) => act(async () => { options()[i].dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true })) })
    const enter = () => act(async () => { prose.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })) })
    const cleanup = async () => { await act(async () => { root.unmount() }); host.remove() }
    return { prose, slash, options, pick, enter, cleanup }
  }

  it('turns the line into the block picked with the mouse and closes the menu', async () => {
    const m = await mount()
    await m.slash()
    expect(m.options()).toHaveLength(BLOCKS.length)
    await m.pick(BLOCKS.findIndex((b) => b.id === 'h2'))
    expect(m.prose.querySelector('h2')).toBeTruthy()
    expect(m.prose.textContent).toBe('')
    expect(m.options()).toHaveLength(0)
    await m.cleanup()
  })

  it('after a mouse pick, Enter does not run a block again even when the block keeps the /query', async () => {
    const run = vi.spyOn(BLOCKS[0], 'run').mockImplementation(() => undefined)
    const m = await mount()
    await m.slash()
    await m.pick(0)
    expect(m.options()).toHaveLength(0)
    await m.enter()
    expect(run).toHaveBeenCalledTimes(1)
    run.mockRestore()
    await m.cleanup()
  })
})
