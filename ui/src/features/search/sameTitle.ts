import type { LibrarySource } from '../sai-home/knowledge/library/model'

/**
 * What tells sources with one title apart, by id: of the folder, the region and the time of import, those in which
 * they differ. Sources that differ in none of them get a number. A title that is there once gets nothing.
 */
export function apartByDetail(sources: readonly LibrarySource[], unplaced: string, lang: string): Map<string, string> {
  const named = new Map<string, LibrarySource[]>()
  for (const s of sources) {
    const title = s.title.trim().toLocaleLowerCase()
    named.set(title, [...(named.get(title) ?? []), s])
  }
  const out = new Map<string, string>()
  for (const same of named.values()) {
    if (same.length < 2) continue
    const facts = [
      same.map((s) => s.source_folder),
      same.map((s) => s.primary_region?.name ?? unplaced),
      same.map((s) => imported(s.imported_at, lang)),
    ].filter((column) => new Set(column).size > 1)
    const lines = same.map((_, n) => facts.map((column) => column[n]).filter(Boolean).join(' · '))
    lines.forEach((line, n) => {
      const alone = line && lines.filter((other) => other === line).length === 1
      out.set(same[n].id, alone ? line : [line, `#${lines.slice(0, n + 1).filter((other) => other === line).length}`].filter(Boolean).join(' · '))
    })
  }
  return out
}

function imported(iso: string | null, lang: string): string {
  const day = new Date(iso ?? '')
  return Number.isNaN(day.getTime()) ? '' : day.toLocaleString(lang, { dateStyle: 'medium', timeStyle: 'short' })
}
