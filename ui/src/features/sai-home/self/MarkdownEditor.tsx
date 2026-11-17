import { Editor, Extension, type Range } from '@tiptap/core'
import { Paragraph } from '@tiptap/extension-paragraph'
import { TaskItem, TaskList } from '@tiptap/extension-list'
import { Placeholder } from '@tiptap/extensions'
import { Markdown } from '@tiptap/markdown'
import { EditorContent, useEditor } from '@tiptap/react'
import StarterKit from '@tiptap/starter-kit'
import Suggestion, { type SuggestionKeyDownProps, type SuggestionProps } from '@tiptap/suggestion'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * The one file that knows Tiptap. Outside it the note is a Markdown string: `value` in, `onChange` out.
 * Replacing the editor (for example with BlockNote) changes this file only.
 */

type Block = { id: string; run: (editor: Editor, range: Range) => void }

const BLOCKS: Block[] = [
  { id: 'h1', run: (e, r) => e.chain().focus().deleteRange(r).setNode('heading', { level: 1 }).run() },
  { id: 'h2', run: (e, r) => e.chain().focus().deleteRange(r).setNode('heading', { level: 2 }).run() },
  { id: 'h3', run: (e, r) => e.chain().focus().deleteRange(r).setNode('heading', { level: 3 }).run() },
  { id: 'bullet', run: (e, r) => e.chain().focus().deleteRange(r).toggleBulletList().run() },
  { id: 'ordered', run: (e, r) => e.chain().focus().deleteRange(r).toggleOrderedList().run() },
  { id: 'todo', run: (e, r) => e.chain().focus().deleteRange(r).toggleTaskList().run() },
  { id: 'quote', run: (e, r) => e.chain().focus().deleteRange(r).toggleBlockquote().run() },
  { id: 'divider', run: (e, r) => e.chain().focus().deleteRange(r).setHorizontalRule().run() },
]

type Menu = { items: Block[]; index: number; range: Range; rect: DOMRect | null }

function slashMenu(setMenu: (m: Menu | null) => void, label: (id: string) => string, menuRef: { current: Menu | null }) {
  return Extension.create({
    name: 'slashMenu',
    addProseMirrorPlugins() {
      return [Suggestion<Block>({
        editor: this.editor,
        char: '/',
        startOfLine: false,
        items: ({ query }) => BLOCKS.filter((b) => !query || label(b.id).toLowerCase().includes(query.toLowerCase()) || b.id.startsWith(query.toLowerCase())),
        command: ({ editor, range, props }) => props.run(editor, range),
        render: () => {
          let current: SuggestionProps<Block> | null = null
          const show = (p: SuggestionProps<Block>, index = 0) => {
            current = p
            setMenu(p.items.length ? { items: p.items, index, range: p.range, rect: p.clientRect?.() ?? null } : null)
          }
          return {
            onStart: (p) => show(p),
            onUpdate: (p) => show(p),
            onExit: () => { current = null; setMenu(null) },
            onKeyDown: ({ event }: SuggestionKeyDownProps) => {
              const m = menuRef.current
              if (!current || !m) return false
              if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                const step = event.key === 'ArrowDown' ? 1 : -1
                setMenu({ ...m, index: (m.index + step + m.items.length) % m.items.length })
                return true
              }
              if (event.key === 'Enter') {
                current.command(m.items[m.index])
                return true
              }
              if (event.key === 'Escape') {
                setMenu(null)
                return true
              }
              return false
            },
          }
        },
      })]
    },
  })
}

// Lines of paragraph text that Markdown would read as a heading, list, quote, fence, rule or setext underline.
const BLOCK_MARKER = /^( {0,3})(#{1,6}(?=[ \t]|$)|[-+*](?=[ \t]|$)|>|`{3}|~{3}|[-=_]+[ \t]*$)/gm
const ORDERED_MARKER = /^( {0,3}\d{1,9})([.)])(?=[ \t]|$)/gm

/** A backslash before the marker keeps the text a paragraph when the note is read back. */
const escapeBlockMarkers = (markdown: string) =>
  markdown.replace(ORDERED_MARKER, '$1\\$2').replace(BLOCK_MARKER, '$1\\$2')

const NoteParagraph = Paragraph.extend({
  renderMarkdown(node, helpers, context) {
    return escapeBlockMarkers(this.parent?.(node, helpers, context) ?? '')
  },
})

/** The blocks the note supports. The editor and the round trip below use the same list. */
const noteExtensions = (todoLabel: (text: string) => string = (text) => text) => [
  StarterKit.configure({ paragraph: false, code: false, codeBlock: false, strike: false, underline: false, link: false }),
  NoteParagraph,
  TaskList,
  TaskItem.configure({ nested: true, a11y: { checkboxLabel: (node) => todoLabel(node.textContent) } }),
  Markdown,
]

/** Markdown in, through the editor's document, Markdown out: what a save stores and a reload shows. */
export function markdownRoundTrip(markdown: string): string {
  const editor = new Editor({ extensions: noteExtensions(), content: markdown, contentType: 'markdown' })
  const out = editor.getMarkdown()
  editor.destroy()
  return out
}

/**
 * `focusEnd`: each new number puts the cursor at the end, on the empty line under a closing heading.
 * The caller bumps it when the person picks a suggested heading; a new `value` alone never moves focus.
 */
export function MarkdownEditor({ value, onChange, focusEnd = 0 }: { value: string; onChange: (markdown: string) => void; focusEnd?: number }) {
  const { t } = useTranslation('saiSelf')
  const [menu, setMenuState] = useState<Menu | null>(null)
  const menuRef = useRef<Menu | null>(null)
  const setMenu = (m: Menu | null) => { menuRef.current = m; setMenuState(m) }
  const emitted = useRef(value)
  const onChangeRef = useRef(onChange)
  onChangeRef.current = onChange
  const label = (id: string) => t(`note.block.${id}`)

  const editor = useEditor({
    extensions: [...noteExtensions((text) => t('note.todoLabel', { text })), Placeholder.configure({ placeholder: t('note.placeholder') }), slashMenu(setMenu, label, menuRef)],
    content: value,
    contentType: 'markdown',
    editorProps: { attributes: { 'aria-label': t('note.editorLabel'), 'aria-multiline': 'true', role: 'textbox', class: 'sn-note-prose' } },
    onUpdate: ({ editor: e }) => {
      const md = e.getMarkdown()
      emitted.current = md
      onChangeRef.current(md)
    },
  })

  // A value the editor did not emit (a suggested heading, the other window's version) replaces the content quietly.
  useEffect(() => {
    if (!editor || value === emitted.current) return
    emitted.current = value
    editor.commands.setContent(value, { contentType: 'markdown', emitUpdate: false })
  }, [editor, value])

  // StarterKit's trailing node keeps an empty paragraph after a closing heading, so the end is the line under it.
  useEffect(() => {
    if (editor && focusEnd) editor.commands.focus('end')
  }, [editor, focusEnd])

  return (
    <div className="sn-note-editor">
      <EditorContent editor={editor} />
      {/* The shared dropdown look. Focus stays in the editor (the slash keys drive the list), so rows are options, not buttons. */}
      {menu && (
        <div className="sai-pop sn-note-menu" style={menu.rect ? { top: menu.rect.bottom + 4, left: menu.rect.left } : undefined}>
          <ul className="d-menu" role="listbox" aria-label={t('note.menuLabel')}>
            {menu.items.map((b, i) => (
              <li key={b.id} role="none">
                <div role="option" aria-selected={i === menu.index} className={i === menu.index ? 'd-menu-focus' : undefined}
                  onMouseDown={(e) => { e.preventDefault(); if (editor) { b.run(editor, menu.range); setMenu(null) } }}>
                  {label(b.id)}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
