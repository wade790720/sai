import type { GrowthOutcome } from '../../../lib/runtimeApi'

/** SPEC skills.format, checked again by the runtime. */
export const NAME_MAX = 64
export const DESCRIPTION_MAX = 1024
export const BODY_MAX_BYTES = 50 * 1024
export const PACKAGE_MAX_BYTES = 2 * 1024 * 1024
const NAME_RE = /^[a-z0-9-]{1,64}$/

export type SkillDraft = { name: string; description: string; body: string; /** other frontmatter lines, kept as written */ extra: string }
export type SkillProblem = 'nameEmpty' | 'nameChars' | 'nameLong' | 'descriptionEmpty' | 'descriptionLong' | 'bodyLarge'

/** Characters as the runtime counts them (code points, not UTF-16 units). */
export const charCount = (s: string) => [...s].length

function scalar(raw: string): string | null {
  const v = raw.trim()
  if (v.startsWith('"')) {
    try { return JSON.parse(v) as string } catch { return null }
  }
  if (v.startsWith("'")) return v.endsWith("'") && v.length > 1 ? v.slice(1, -1).replace(/''/g, "'") : null
  if (/^[|>][-+]?$/.test(v)) return null // block scalars: not edited here
  return v
}

/** The frontmatter lines and the body lines, or null without a closing `---`. */
function split(text: string): { front: string[]; body: string[] } | null {
  const lines = text.replace(/^﻿/, '').split(/\r?\n/)
  if (lines[0]?.trim() !== '---') return null
  const end = lines.findIndex((l, i) => i > 0 && l.trim() === '---')
  return end < 0 ? null : { front: lines.slice(1, end), body: lines.slice(end + 1) }
}

/**
 * Splits SKILL.md into the editor's fields. Only single-line `name:` and
 * `description:` values are read; every other frontmatter line is kept as is.
 * shortcut: no full YAML parser, enough for drafts Sai writes; upgrade if people paste block scalars.
 */
export function parseSkillMd(text: string): SkillDraft | null {
  const parts = split(text)
  if (!parts) return null
  let name = ''
  let description = ''
  const extra: string[] = []
  for (const line of parts.front) {
    const m = /^(name|description):(.*)$/.exec(line)
    if (!m) { extra.push(line); continue }
    const v = scalar(m[2])
    if (v === null) return null
    if (m[1] === 'name') name = v
    else description = v
  }
  return { name, description, body: parts.body.join('\n').replace(/^\n/, ''), extra: extra.join('\n') }
}

/** A JSON string is a valid YAML double-quoted scalar, so any description round-trips. */
export function composeSkillMd(d: SkillDraft): string {
  const extra = d.extra.trim() ? `${d.extra.replace(/\n+$/, '')}\n` : ''
  return `---\nname: ${d.name}\ndescription: ${JSON.stringify(d.description)}\n${extra}---\n\n${d.body}`
}

export function validateSkill(d: Pick<SkillDraft, 'name' | 'description' | 'body'>): SkillProblem[] {
  const out: SkillProblem[] = []
  if (!d.name) out.push('nameEmpty')
  else if (charCount(d.name) > NAME_MAX) out.push('nameLong')
  else if (!NAME_RE.test(d.name)) out.push('nameChars')
  if (!d.description.trim()) out.push('descriptionEmpty')
  else if (charCount(d.description) > DESCRIPTION_MAX) out.push('descriptionLong')
  if (new TextEncoder().encode(d.body).length > BODY_MAX_BYTES) out.push('bodyLarge')
  return out
}

/** The markdown after the frontmatter, for the rendered view. */
export function skillBody(text: string): string {
  const parts = split(text)
  return parts ? parts.body.join('\n') : text
}

/** Base64 of the file's bytes, in chunks so large files do not overflow the call stack. */
export function toBase64(bytes: Uint8Array): string {
  let bin = ''
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(bin)
}

export type Feedback = 'useful' | 'notUseful' | null

/** Only the person's own confirmed ACCEPTED / REJECTED counts as their answer to "Useful?". */
export function feedbackOf(o: Pick<GrowthOutcome, 'outcome_type' | 'user_confirmed'> | null): Feedback {
  if (!o || !o.user_confirmed) return null
  return o.outcome_type === 'ACCEPTED' ? 'useful' : o.outcome_type === 'REJECTED' ? 'notUseful' : null
}

/** Runtime error codes with their own sentence in saiSkills `errors.*`; anything else is `errors.unknown`. */
export const KNOWN_ERRORS = new Set([
  'invalid_frontmatter', 'invalid_name', 'invalid_description', 'body_too_large', 'package_too_large', 'invalid_zip',
  'symlink_not_allowed', 'unsafe_path', 'too_many_files', 'skill_md_missing', 'skill_md_not_utf8', 'skill_name_taken',
  'invalid_base64', 'pattern_not_found', 'pattern_not_confirmed', 'skill_not_found', 'skill_not_installed', 'not_a_zip',
])
export const errorKey = (code: string | null | undefined) => `errors.${code && KNOWN_ERRORS.has(code) ? code : 'unknown'}`
