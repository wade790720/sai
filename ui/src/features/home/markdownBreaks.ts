/**
 * Turn a literal `<br>` in model output into a real line break.
 *
 * REALUSE-CORR-001 D, found in real use: an answer containing a comparison
 * table showed `<br>` as visible text in the middle of the prose.
 *
 * A GFM table cell cannot contain a newline, so `<br>` is the conventional way
 * to break a line inside one, and models use it constantly. Raw HTML is
 * disabled in MarkdownMessage (no rehype-raw) and stays disabled, so remark
 * parsed the tag into an `html` node and react-markdown printed its value
 * verbatim.
 *
 * This is deliberately not a door into rehype-raw:
 *
 *   - an `html` node is converted ONLY when it is nothing but a break tag;
 *     any other markup remains an inert html node rendered as plain text
 *   - the only node type produced is `break`
 *   - `code` and `inlineCode` are mdast leaves carrying `value` rather than
 *     `children`, so a `<br>` someone is genuinely asking about survives
 *     untouched inside backticks or a fence
 *
 * It also has to happen on the tree rather than on the source string:
 * rewriting `<br>` to "\n" before parsing would terminate the table row and
 * destroy the table.
 */

const LITERAL_BR = /<br\s*\/?>/gi
const ONLY_BR = /^<br\s*\/?>$/i

interface MdastNode {
  type?: string
  value?: string
  children?: MdastNode[]
}

export function remarkLiteralBreaks() {
  return (tree: MdastNode): void => {
    const walk = (node: MdastNode): void => {
      if (!Array.isArray(node.children)) return
      const out: MdastNode[] = []
      for (const child of node.children) {
        if (child.type === 'html' && ONLY_BR.test((child.value || '').trim())) {
          out.push({ type: 'break' })
          continue
        }
        if (child.type === 'text' && typeof child.value === 'string') {
          const parts = child.value.split(LITERAL_BR)
          if (parts.length === 1) {
            out.push(child)
            continue
          }
          parts.forEach((part, i) => {
            if (part) out.push({ type: 'text', value: part })
            if (i < parts.length - 1) out.push({ type: 'break' })
          })
          continue
        }
        walk(child)
        out.push(child)
      }
      node.children = out
    }
    walk(tree)
  }
}
