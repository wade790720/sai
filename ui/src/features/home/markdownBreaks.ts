/**
 * REALUSE-CORR-001 D: a GFM table cell cannot hold a newline, so models break
 * lines inside one with `<br>`. Raw HTML stays disabled in MarkdownMessage, so
 * remark kept the tag as an `html` node and react-markdown printed it as text.
 * Only an `html` node that is nothing but a break tag becomes a `break`, never
 * a door into rehype-raw. `code` and `inlineCode` carry `value`, not
 * `children`, so a `<br>` inside backticks survives. This runs on the tree
 * because rewriting `<br>` in the source would end the table row.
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
