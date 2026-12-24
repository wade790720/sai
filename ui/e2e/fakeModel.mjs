import http from 'node:http'

export const MOCK_REPLY = 'MOCK 回答：這是測試用的模擬模型。'
export const MOCK_IMAGE_TEXT = 'MOCK 圖上文字：總額 NT$ 1,280'
export const MOCK_STEPS = 'MOCK 回答：照這三步做。\n\n1. 第一步\n2. 第二步\n3. 第三步\n\n- 甲項\n- 乙項'
export const MOCK_CITED = 'MOCK 引用回答：'

function refine(prompt) {
  const last = [...prompt.matchAll(/^\[(segment\.[^\s\]·]+)[^\]]*\]\s*([^，。\n]+)/gm)].at(-1)
  return { key_points: [], sections: last ? [{ heading: last[2], segment: last[1] }] : [] }
}

// One logic sentence on the first catalogue source, so a region essence can be extracted and saved. With two sources
// the first two disagree, quoting a line of each, so the conflict block and the 有矛盾 tag can be seen.
function essence(prompt) {
  const rows = prompt.split('\n').filter((line) => line.startsWith('{"id"')).map((line) => JSON.parse(line))
  const id = rows[0]?.id
  const quote = (row) => (row.text.split('\n').find((line) => line.trim() && !line.startsWith('#')) ?? '').trim().slice(0, 12)
  const conflicts = rows.length > 1 && quote(rows[0]) && quote(rows[1])
    ? [{ about: 'MOCK 該不該先做', sides: [
      { source_id: rows[0].id, quote: quote(rows[0]), position: 'MOCK 先做' },
      { source_id: rows[1].id, quote: quote(rows[1]), position: 'MOCK 先不做' },
    ], same_case: 'MOCK 同一個決定', can_both_hold: false }]
    : []
  return {
    stances: [], logic: id ? [{ support: [], source_ids: [id], text: 'MOCK 跨書整理的一句。', kind: 'inferred' }] : [], conflicts,
    summary: 'MOCK 跨書整理摘要先講**第一個重點**。\n\nMOCK 第二段講**第二個重點**。',
  }
}

function reorg(prompt) {
  const regions = JSON.parse(/^REGIONS:\n(.*)$/m.exec(prompt)?.[1] ?? '[]')
  const row = JSON.parse(prompt.split('CATALOGUE:\n')[1]?.split('\n')[0] || 'null')
  const target = row && regions.find((r) => r.id !== row.region_id)
  if (!target) return { proposals: [] }
  return { proposals: [{ source_id: row.id, region_id: target.id, new_region: null, title: null, reason: 'MOCK 提議' }] }
}

function answer(body) {
  if (body.messages?.some((m) => Array.isArray(m.content) && m.content.some((p) => p.type === 'image_url'))) {
    return JSON.stringify({ image_kind: 'screenshot', visible_text: MOCK_IMAGE_TEXT, description: 'MOCK 圖片描述', uncertain: '' })
  }
  const system = body.messages?.find((m) => m.role === 'system')?.content ?? ''
  const prompt = body.messages?.filter((m) => m.role === 'user').map((m) => m.content).join('\n') ?? ''
  if (prompt.includes('\nRUN TITLES: ')) return JSON.stringify(reorg(prompt))
  if (prompt.includes('MOCK 引用')) {
    // Cites the later source first, so the source list's ids come out of order.
    const [a, b] = [...new Set([...prompt.matchAll(/^\[(S\d+)\]/gm)].map((m) => m[1]))]
    return `${MOCK_CITED}先看 [${b}]，再看 [${a}]。`
  }
  if (prompt.includes('MOCK 步驟')) return MOCK_STEPS
  if (system.includes('You choose its key points')) return JSON.stringify(refine(prompt))
  if (system.includes("You read a small catalogue of the user's own sources")) return JSON.stringify(essence(prompt))
  if (system.includes('You join partial summaries')) return JSON.stringify({ summary: 'MOCK 合併後的摘要講**共同的重點**。\n\nMOCK 第二段講**各批的差別**。' })
  if (system.includes('You read one conversation turn')) {
    const said = [
      ['PREFERENCE', '表格', '我比較喜歡用表格整理資料。'],
      ['PROJECT', '讀書會網站', '我正在做一個讀書會網站。'],
      ['PREFERENCE', '整理', '我同學說我很會整理。'],
    ]
    const self_items = said.filter(([, , content]) => prompt.includes(content))
      .map(([category, title, content]) => ({ category, title, content, origin: 'USER_STATEMENT', sensitive: false }))
    return JSON.stringify({ self_items, domain_signals: [] })
  }
  const grown = system.includes('worth remembering as durable knowledge') && /MOCK 長出 (\S+)/.exec(prompt)
  if (grown) return JSON.stringify({ no_change_reason: null, concepts: [{ canonical_name: grown[1], aliases: [], description: 'MOCK 概念', use_existing: null, origin: 'ASSISTANT_INFERENCE', rationale: 'MOCK 測試用', material: '', support: '' }] })
  // The last place it stands: on a question from a source page the page's summary, which has no [S#], comes first.
  const at = prompt.lastIndexOf(MOCK_IMAGE_TEXT)
  if (at >= 0) {
    const cite = [...prompt.slice(0, at).matchAll(/^\[(S\d+)\]/gm)].at(-1)?.[1]
    return `${MOCK_REPLY}圖上寫「${MOCK_IMAGE_TEXT}」${cite ? `[${cite}]` : ''}。`
  }
  return MOCK_REPLY
}

export function startFakeModel(port) {
  const server = http.createServer((req, res) => {
    const send = (code, json) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(json)) }
    if (req.method === 'GET' && req.url.endsWith('/models')) return send(200, { object: 'list', data: [{ id: 'qwen2.5:7b', object: 'model' }] })
    if (req.method !== 'POST' || !req.url.endsWith('/chat/completions')) return send(404, { error: 'not found' })
    let raw = ''
    req.on('data', (c) => (raw += c))
    req.on('end', () => {
      let body = {}
      try { body = JSON.parse(raw) } catch { return send(400, { error: 'bad json' }) }
      const text = answer(body)
      const usage = { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 }
      if (!body.stream) {
        return send(200, { id: 'mock', object: 'chat.completion', model: body.model, choices: [{ index: 0, finish_reason: 'stop', message: { role: 'assistant', content: text } }], usage })
      }
      // The first piece waits so the stage line stays on screen. Later pieces wait so a stop click can land between them.
      res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store' })
      const pieces = []
      const size = Math.max(1, Math.ceil([...text].length / 4))
      const chars = [...text]
      for (let i = 0; i < chars.length; i += size) pieces.push(chars.slice(i, i + size).join(''))
      let i = 0
      let closed = false
      // The request's own close fires when its body is read, before any chunk is written.
      res.on('close', () => { closed = true })
      const writePiece = () => {
        if (closed) { res.end(); return }
        if (i < pieces.length) {
          const delta = { id: 'mock', object: 'chat.completion.chunk', choices: [{ index: 0, delta: { content: pieces[i] }, finish_reason: null }] }
          res.write(`data: ${JSON.stringify(delta)}\n\n`)
          i += 1
          setTimeout(writePiece, 800)
          return
        }
        res.write(`data: ${JSON.stringify({ id: 'mock', object: 'chat.completion.chunk', choices: [], usage })}\n\n`)
        res.write('data: [DONE]\n\n')
        res.end()
      }
      // The runtime has already sent the stage events. This pause keeps them on screen.
      setTimeout(writePiece, 800)
    })
  })
  server.listen(Number(port), '127.0.0.1')
  return server
}
