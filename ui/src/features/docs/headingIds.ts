import type { Root, RootContent } from 'hast'

export function headingSlug(text: string) {
  return text.trim().toLocaleLowerCase().replace(/[^\p{L}\p{N}\s-]/gu, '').replace(/\s+/g, '-') || 'section'
}
export function documentOutline(body: string) {
  const headings: { title: string; id: string; level: number }[] = []
  const used = new Map<string, number>()
  let fence = false
  for (const line of body.split('\n')) {
    if (/^\s*(```|~~~)/.test(line)) { fence = !fence; continue }
    if (fence) continue
    const match = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(line)
    if (!match) continue
    const title = match[2].replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/[`*_]/g, '')
    const base = headingSlug(title), n = used.get(base) || 0
    used.set(base, n + 1)
    headings.push({ title, id: n ? `${base}-${n}` : base, level: match[1].length })
  }
  return headings
}
/** Attach stable HTML anchors; Markdown text and canonical body are untouched. */
export function headingIds() {
  return (tree: Root) => {
    const used = new Map<string, number>()
    const text = (node: Root | RootContent): string => 'value' in node ? node.value : 'children' in node ? node.children.map(text).join('') : ''
    const visit = (node: Root | RootContent) => {
      if (node.type === 'element' && /^h[1-6]$/.test(node.tagName)) {
        const base = headingSlug(text(node)), n = used.get(base) || 0
        used.set(base, n + 1); node.properties.id = n ? `${base}-${n}` : base
      }
      if ('children' in node) node.children.forEach(visit)
    }
    visit(tree)
  }
}
