// MOCK model: an OpenAI-compatible server on loopback that the isolated runtime uses as its
// "local" provider (SAI_LOCAL_BASE_URL). No real model is called. It answers three kinds of request:
// 提煉 (refine, JSON with one key point quoted from the first segment), 整理 (reorg, one proposal that
// moves the first catalogue source to another region), and anything else (a plain MOCK reply).
import http from 'node:http'

export const MOCK_REPLY = 'MOCK 回答：這是測試用的模擬模型。'

function refine(prompt) {
  const m = /\[(segment\.[^\s\]·]+)[^\]]*\]\s*(.+)/.exec(prompt)
  if (!m) return null
  const quote = m[2].trim().slice(0, 12)
  const cite = [{ segment_id: m[1], quote }]
  return { key_points: [{ text: quote, citations: cite }], sections: [{ heading: 'MOCK 重點', continues: false, blocks: [{ kind: 'paragraph', text: quote, citations: cite }] }] }
}

function reorg(prompt) {
  const regions = JSON.parse(/^REGIONS:\n(.*)$/m.exec(prompt)?.[1] ?? '[]')
  const row = JSON.parse(prompt.split('CATALOGUE:\n')[1]?.split('\n')[0] || 'null')
  const target = row && regions.find((r) => r.id !== row.region_id)
  if (!target) return { proposals: [] }
  return { proposals: [{ source_id: row.id, region_id: target.id, new_region: null, title: null, reason: 'MOCK 提議' }] }
}

function answer(body) {
  const system = body.messages?.find((m) => m.role === 'system')?.content ?? ''
  const prompt = body.messages?.filter((m) => m.role === 'user').map((m) => m.content).join('\n') ?? ''
  if (prompt.startsWith('REGIONS:\n')) return JSON.stringify(reorg(prompt))
  if (system.includes('refined draft')) return JSON.stringify(refine(prompt) ?? {})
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
      send(200, { id: 'mock', object: 'chat.completion', model: body.model, choices: [{ index: 0, finish_reason: 'stop', message: { role: 'assistant', content: answer(body) } }], usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 } })
    })
  })
  server.listen(Number(port), '127.0.0.1')
  return server
}
