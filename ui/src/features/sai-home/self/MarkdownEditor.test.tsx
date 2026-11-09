/**
 * @vitest-environment happy-dom
 *
 * The note is Markdown outside the editor: what is saved comes back unchanged, and Tiptap stays in one file.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'
import { markdownRoundTrip } from './MarkdownEditor'

const SRC = join(__dirname, '..', '..', '..')

/** Every block the editor makes, with Chinese text. tests/test_about_you_330.py stores the same string. */
const ALL_BLOCKS = [
  '# 個性', '', '## 最喜歡的電影', '', '### 小標', '', '- 花樣年華', '- 千與千尋', '',
  '1. 第一', '2. 第二', '', '- [ ] 待辦', '- [x] 完成', '', '> 引用一句話', '', '---', '',
  '**粗體**與*斜體*的中文段落。',
].join('\n')

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'generated' ? [] : sourceFiles(path)
    return /\.(ts|tsx|js|jsx)$/.test(name) ? [path] : []
  })
}

describe('MarkdownEditor', () => {
  it('gives back every block type and Chinese text unchanged', () => {
    expect(markdownRoundTrip(ALL_BLOCKS)).toBe(ALL_BLOCKS)
  })

  it.each([
    ['heading 1', '# 個性'],
    ['heading 2', '## 信仰'],
    ['heading 3', '### 信念'],
    ['bulleted list', '- 一\n- 二'],
    ['numbered list', '1. 一\n2. 二'],
    ['to-do', '- [ ] 還沒做\n- [x] 做完了'],
    ['quote', '> 自己寫的頁面不全然正確'],
    ['divider', '前\n\n---\n\n後'],
    ['bold and italic', '**想顯化的事**和*目標*'],
    ['empty', ''],
  ])('round-trips %s', (_name, md) => {
    expect(markdownRoundTrip(md)).toBe(md)
  })

  it('is the only source file that imports Tiptap', () => {
    const users = sourceFiles(SRC)
      .filter((f) => !f.endsWith('.test.tsx') && !f.endsWith('.test.ts'))
      .filter((f) => readFileSync(f, 'utf8').includes('@tiptap'))
      .map((f) => relative(SRC, f).replaceAll('\\', '/'))
    expect(users).toEqual(['features/sai-home/self/MarkdownEditor.tsx'])
  })

  it('uses MIT Tiptap packages only (no Tiptap Pro)', () => {
    const pkg = JSON.parse(readFileSync(join(SRC, '..', 'package.json'), 'utf8')) as { dependencies: Record<string, string> }
    const tiptap = Object.keys(pkg.dependencies).filter((n) => n.startsWith('@tiptap'))
    expect(tiptap.length).toBeGreaterThan(0)
    for (const name of tiptap) {
      const meta = JSON.parse(readFileSync(join(SRC, '..', 'node_modules', name, 'package.json'), 'utf8')) as { license: string }
      expect(`${name} ${meta.license}`).toBe(`${name} MIT`)
    }
    expect(tiptap.some((n) => n.includes('pro'))).toBe(false)
  })
})
