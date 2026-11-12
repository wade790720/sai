/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'
import { OriginalMarkdown } from './OriginalMarkdown'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const SOURCE = `# 標題

> 引用的一句

**粗體**

- 一
- 二

| 欄 | 值 |
| --- | --- |
| 甲 | 乙 |

\`inline\`

\`\`\`js
const wide = '0123456789'.repeat(8)
\`\`\`

[網站](https://example.com/a)
[信](mailto:a@b.c)
[壞](javascript:alert(1))
[相對](/etc/passwd)

![外圖](https://evil.test/a.png)

<script>alert(1)</script>
<img src="https://evil.test/b.png" onerror="alert(1)">
`

let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
})

describe('a library markdown original', () => {
  it('renders the file and does not run HTML, load images, or keep unsafe links', async () => {
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root?.render(<OriginalMarkdown content={SOURCE} />) })
    const text = host.textContent ?? ''
    expect(host.querySelector('h1')?.textContent).toBe('標題')
    expect(host.querySelector('blockquote')?.textContent).toContain('引用的一句')
    expect(host.querySelector('strong')?.textContent).toBe('粗體')
    expect([...host.querySelectorAll('li')].map((li) => li.textContent)).toEqual(['一', '二'])
    expect(host.querySelector('table')).toBeTruthy()
    expect(host.querySelector('.sai-prose__table-scroll')).toBeTruthy()
    expect(host.querySelector('.sai-code')).toBeTruthy()
    expect(text).not.toContain('**')
    expect(text).not.toContain('| --- |')
    expect(host.querySelector('blockquote')).toBeTruthy()
    const hrefs = [...host.querySelectorAll('a')].map((a) => a.getAttribute('href'))
    expect(hrefs).toEqual(['https://example.com/a', 'mailto:a@b.c', 'https://evil.test/a.png'])
    expect(host.querySelector('img')).toBeNull()
    expect(host.querySelector('script')).toBeNull()
    expect(text).toContain('外圖')
    host.remove()
  })
})
