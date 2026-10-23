import { describe, expect, it } from 'vitest'
import { composeSkillMd, errorKey, feedbackOf, parseSkillMd, skillBody, toBase64, validateSkill } from './model'

const md = "---\nname: weekly-review\ndescription: 'Use when it''s Friday'\nlicense: MIT\n---\n\n# Weekly\nStep one.\n"

describe('SKILL.md frontmatter', () => {
  it('reads name, description and keeps unknown keys', () => {
    expect(parseSkillMd(md)).toEqual({ name: 'weekly-review', description: "Use when it's Friday", body: '# Weekly\nStep one.\n', extra: 'license: MIT' })
  })

  it('reads a double-quoted description and round-trips through compose', () => {
    const d = { name: 'a-b', description: 'Use when "quoted": yes 中', body: 'Body', extra: 'license: MIT' }
    expect(parseSkillMd(composeSkillMd(d))).toEqual(d)
  })

  it('refuses text without frontmatter or with a block scalar', () => {
    expect(parseSkillMd('# no frontmatter')).toBeNull()
    expect(parseSkillMd('---\nname: a\n')).toBeNull()
    expect(parseSkillMd('---\nname: a\ndescription: >\n  long\n---\nx')).toBeNull()
  })

  it('gives the body after the frontmatter', () => {
    expect(skillBody(md)).toBe('\n# Weekly\nStep one.\n')
    expect(skillBody('plain')).toBe('plain')
  })
})

describe('validation limits', () => {
  const ok = { name: 'ok-name', description: 'Use when x', body: '' }
  it('accepts a valid skill', () => expect(validateSkill(ok)).toEqual([]))
  it('checks the name', () => {
    expect(validateSkill({ ...ok, name: '' })).toEqual(['nameEmpty'])
    expect(validateSkill({ ...ok, name: 'Bad Name' })).toEqual(['nameChars'])
    expect(validateSkill({ ...ok, name: 'a'.repeat(64) })).toEqual([])
    expect(validateSkill({ ...ok, name: 'a'.repeat(65) })).toEqual(['nameLong'])
  })
  it('checks the description in characters, not UTF-16 units', () => {
    expect(validateSkill({ ...ok, description: '  ' })).toEqual(['descriptionEmpty'])
    expect(validateSkill({ ...ok, description: '\u{1F600}'.repeat(1024) })).toEqual([])
    expect(validateSkill({ ...ok, description: 'x'.repeat(1025) })).toEqual(['descriptionLong'])
  })
  it('checks the body in UTF-8 bytes', () => {
    expect(validateSkill({ ...ok, body: '中'.repeat(17_067) })).toEqual(['bodyLarge'])
    expect(validateSkill({ ...ok, body: 'x'.repeat(50 * 1024) })).toEqual([])
  })
})

describe('base64 of files', () => {
  const back = (b64: string) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))
  it('encodes known bytes and round-trips a file larger than one chunk', () => {
    expect(toBase64(new Uint8Array([0, 1, 2, 250, 255]))).toBe('AAEC+v8=')
    expect(toBase64(new Uint8Array())).toBe('')
    const big = new Uint8Array(200_000).map((_, i) => (i * 31) % 256)
    expect(back(toBase64(big))).toEqual(big)
  })
})

describe('feedback state', () => {
  it('maps only confirmed ACCEPTED / REJECTED', () => {
    expect(feedbackOf(null)).toBeNull()
    expect(feedbackOf({ outcome_type: 'ACCEPTED', user_confirmed: true })).toBe('useful')
    expect(feedbackOf({ outcome_type: 'REJECTED', user_confirmed: true })).toBe('notUseful')
    expect(feedbackOf({ outcome_type: 'ACCEPTED', user_confirmed: false })).toBeNull()
    expect(feedbackOf({ outcome_type: 'SUCCESS', user_confirmed: true })).toBeNull()
  })
  it('maps unknown error codes to one plain sentence', () => {
    expect(errorKey('invalid_name')).toBe('errors.invalid_name')
    expect(errorKey('boom')).toBe('errors.unknown')
    expect(errorKey(null)).toBe('errors.unknown')
  })
})
