import { Extension } from '@tiptap/core'
import { Placeholder } from '@tiptap/extensions'
import { EditorContent, useEditor } from '@tiptap/react'
import Suggestion, { type SuggestionKeyDownProps, type SuggestionProps } from '@tiptap/suggestion'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { BLOCKS, noteExtensions, type Block } from './noteMarkdown'

// The plugin's closure owns the menu; the component only draws it and hands a mouse pick back through `pick`.
type Menu = { items: Block[]; index: number; rect: DOMRect | null; pick: (b: Block) => void }

function slashMenu(onMenu: (m: Menu | null) => void, label: (id: string) => string) {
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
          let menu: Menu | null = null
          const setMenu = (m: Menu | null) => { menu = m; onMenu(m) }
          const pick = (b: Block) => { current?.command(b); setMenu(null) }
          const show = (p: SuggestionProps<Block>, index = 0) => {
            current = p
            setMenu(p.items.length ? { items: p.items, index, rect: p.clientRect?.() ?? null, pick } : null)
          }
          return {
            onStart: (p) => show(p),
            onUpdate: (p) => show(p),
            onExit: () => { current = null; setMenu(null) },
            onKeyDown: ({ event }: SuggestionKeyDownProps) => {
              const m = menu
              if (!current || !m) return false
              if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                const step = event.key === 'ArrowDown' ? 1 : -1
                setMenu({ ...m, index: (m.index + step + m.items.length) % m.items.length })
                return true
              }
              if (event.key === 'Enter') {
                pick(m.items[m.index])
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

/**
 * `focusEnd`: each new number puts the cursor at the end, on the empty line under a closing heading.
 * The caller bumps it when the person picks a suggested heading; a new `value` alone never moves focus.
 */
export function MarkdownEditor({ value, onChange, focusEnd = 0 }: { value: string; onChange: (markdown: string) => void; focusEnd?: number }) {
  const { t } = useTranslation('saiSelf')
  const [menu, setMenu] = useState<Menu | null>(null)
  const emitted = useRef(value)
  const onChangeRef = useRef(onChange)
  useLayoutEffect(() => { onChangeRef.current = onChange })
  const label = (id: string) => t(`note.block.${id}`)

  const editor = useEditor({
    extensions: [...noteExtensions((text) => t('note.todoLabel', { text })), Placeholder.configure({ placeholder: t('note.placeholder') }), slashMenu(setMenu, label)],
    content: value,
    contentType: 'markdown',
    editorProps: { attributes: { 'aria-label': t('note.editorLabel'), 'aria-multiline': 'true', role: 'textbox', class: 'sn-note-prose' } },
    onUpdate: ({ editor: e }) => {
      const md = e.getMarkdown()
      emitted.current = md
      onChangeRef.current(md)
    },
  })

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
      {menu && (
        <div className="sai-pop sn-note-menu" style={menu.rect ? { top: menu.rect.bottom + 4, left: menu.rect.left } : undefined}>
          <ul className="d-menu" role="listbox" aria-label={t('note.menuLabel')}>
            {menu.items.map((b, i) => (
              <li key={b.id} role="none">
                <div role="option" aria-selected={i === menu.index} className={i === menu.index ? 'd-menu-focus' : undefined}
                  onMouseDown={(e) => { e.preventDefault(); menu.pick(b) }}>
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
