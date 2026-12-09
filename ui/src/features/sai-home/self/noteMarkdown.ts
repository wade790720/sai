import { Editor } from '@tiptap/core'
import { Paragraph } from '@tiptap/extension-paragraph'
import { TaskItem, TaskList } from '@tiptap/extension-list'
import { Markdown } from '@tiptap/markdown'
import StarterKit from '@tiptap/starter-kit'

// Lines of paragraph text that Markdown would read as a heading, list, quote, fence, rule or setext underline.
const BLOCK_MARKER = /^( {0,3})(#{1,6}(?=[ \t]|$)|[-+*](?=[ \t]|$)|>|`{3}|~{3}|[-=_]+[ \t]*$)/gm
const ORDERED_MARKER = /^( {0,3}\d{1,9})([.)])(?=[ \t]|$)/gm

const escapeBlockMarkers = (markdown: string) =>
  markdown.replace(ORDERED_MARKER, '$1\\$2').replace(BLOCK_MARKER, '$1\\$2')

const NoteParagraph = Paragraph.extend({
  renderMarkdown(node, helpers, context) {
    return escapeBlockMarkers(this.parent?.(node, helpers, context) ?? '')
  },
})

export const noteExtensions = (todoLabel: (text: string) => string = (text) => text) => [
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
