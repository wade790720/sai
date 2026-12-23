import type { HandbookPassage } from '../../../lib/runtimeApi'

const LIST = /^(\s*)(?:[-*+]|\d+[.)])\s/
export const isRemoved = (p: HandbookPassage) => p.marks[0] === 'removed'
/** Sai's own structure. It carries no quote, and the line above the text says so. */
export const isStructure = (p: HandbookPassage) => p.kind === 'heading' || p.kind === 'rule' || p.kind === 'table_head'

export interface HandbookBlock { id: string; rows: HandbookPassage[]; content: string; /** The passage that starts at each line of `content`. */ at: ReadonlyMap<number, HandbookPassage> }

/** The Markdown blocks of a handbook: a list, a table, or one passage. Neighbours that were removed become one line, in
 * the place of the first. A removed table head stays while a row of its table does: without it the rows are no table. */
export function blocksOf(passages: readonly HandbookPassage[], removed: string): HandbookBlock[] {
  const groups: HandbookPassage[][] = []
  passages.forEach((p, i) => {
    const heads = p.kind === 'table_head' && passages.some((q) => q.block === p.block && !isRemoved(q))
    if (isRemoved(p) && !heads && i > 0 && isRemoved(passages[i - 1])) return
    const last = groups.at(-1)
    // A row without a header is no table in Markdown, so it stands alone and keeps its button.
    const joins = last?.[0].block === p.block && last[0].kind === (p.kind === 'table' ? 'table_head' : 'list') && p.kind !== 'table_head'
    if (joins) last.push(p)
    else groups.push([p])
  })
  return groups.map((rows) => {
    const at = new Map<number, HandbookPassage>()
    let line = 1
    const indent = LIST.exec(rows[0].text)?.[1].length ?? 0
    const texts = rows.map((p, i) => {
      const text = isRemoved(p) ? removedText(rows, i, removed) : level(p, indent)
      at.set(line, p)
      line += text.split('\n').length
      return text
    })
    return { id: rows[0].id, rows, content: texts.join('\n'), at }
  })
}

/** A passage without the indent it had under an item of another block. Four spaces would make it a code block. */
function level({ kind, text }: HandbookPassage, indent: number): string {
  if (kind === 'code') return text
  return text.replace(kind === 'list' ? new RegExp(`^[ \\t]{0,${indent}}`, 'gm') : /^[ \t]+/gm, '')
}

/** The line that stands for a removed passage, shaped so that the list or table around it stays one. */
function removedText(rows: HandbookPassage[], i: number, removed: string): string {
  if (rows.length === 1) return removed
  if (rows[i].kind === 'table') return `| ${removed} |`
  if (rows[i].kind === 'table_head') {
    const cells = rows[i + 1].text.trim().replace(/^\||\|$/g, '').split('|').length
    return `| ${removed} |${' |'.repeat(cells - 1)}\n|${' --- |'.repeat(cells)}`
  }
  const indents = [rows[i - 1], rows[i + 1]].flatMap((p) => { const m = p && LIST.exec(p.text); return m ? [m[1]] : [] })
  return `${indents.sort((a, b) => a.length - b.length)[0] ?? ''}- ${removed}`
}
