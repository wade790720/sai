import i18n from '../../i18n'
import enDocs from '../../locales/en/docs.json'
import enKnowledge from '../../locales/en/knowledge.json'
import zhDocs from '../../locales/zh-TW/docs.json'
import zhKnowledge from '../../locales/zh-TW/knowledge.json'

/** DEV-DOCS-PORTAL-001: added when the portal loads, so a production build carries none of these strings. */
const zh = {
  toc: '文件目錄',
  home: '首頁',
  handbook: '手冊',
  reference: '權威來源',
  devOnly: '開發用 · 只讀',
  openInEditor: '在編輯器開啟',
  copyPath: '複製路徑',
  copied: '已複製',
  devSection: '開發',
  editorLead: '只在開發 build 出現。文件入口的「在編輯器開啟」用這個編輯器開檔並跳到該行。',
  editor: '編輯器',
  editorHint: '預設 Cursor。改成 VS Code 時選 vscode://file/。',
  devTable: '開發中的節點與票',
  devEmpty: '目前沒有開發中的節點。',
  devCols: { node: '節點', problem: '現在在解', tickets: '票' },
  badge: { pending: '待驗收', verified: '代驗', prototype: '原型' },
  mapTitle: '路線圖：目標 × 進度',
  mapLead: '直欄是你要的六件事，橫列是離現在多遠：未來在上、已完善在下。箭頭從地基指向它鋪路的能力。點一個節點：實框是它建立在哪些之上，虛框是它為哪些鋪路。',
  now: '現在在解什麼',
  mapHorizon: '版本',
  horizonAll: '全部版本',
  horizonCriterion: '判準：',
  mapMissing: 'docs bundle 裡沒有 ROADMAP。請重跑 build_docs_bundle.py。',
  mapFilter: '顯示哪些節點',
  mapLegend: '狀態',
  filter: { shipped: '只看已完善', all: '全部', future: '只看未來' },
  status: { shipped: '已完善', in_progress: '開發中', planned: '規劃中', future: '未來' },
  acceptanceLabel: { owner_pending: '待 Owner 驗收', fable_verified: 'Fable 代驗：Owner 授權，測試＋隔離沙盒', live_pending: '待真實環境驗收' },
  panel: { horizon: '版本', why: '為什麼有它', problem: '現在在解', serves: '服務的目標', acceptance: '驗收', layer: '層', stateKey: 'CURRENT_STATE', tickets: '票', decisions: 'ADR', since: '起始', dependsOn: '建立在', dependents: '鋪路給', evidence: '證據' },
}
const en: typeof zh = {
  toc: 'Docs contents',
  home: 'Home',
  handbook: 'Handbook',
  reference: 'Canonical sources',
  devOnly: 'Development only · read-only',
  openInEditor: 'Open in editor',
  copyPath: 'Copy path',
  copied: 'Copied',
  devSection: 'Development',
  editorLead: 'Dev build only. "Open in editor" in the docs portal opens the file at its line in this editor.',
  editor: 'Editor',
  editorHint: 'Cursor by default. Pick vscode://file/ for VS Code.',
  devTable: 'Nodes in progress and their tickets',
  devEmpty: 'No node is in progress.',
  devCols: { node: 'Node', problem: 'Solving now', tickets: 'Tickets' },
  badge: { pending: 'Awaiting acceptance', verified: 'Verified by Fable', prototype: 'Prototype' },
  mapTitle: 'Roadmap: goals × progress',
  mapLead: 'Columns are the six things you want; rows are how far from today, future at the top and shipped at the bottom. Arrows run from a foundation to what it paves the way for. Select a node: a solid frame is what it builds on, a dashed frame is what it paves the way for.',
  now: 'What is being solved now',
  mapHorizon: 'Version',
  horizonAll: 'All versions',
  horizonCriterion: 'Done when: ',
  mapMissing: 'The docs bundle has no ROADMAP. Run build_docs_bundle.py again.',
  mapFilter: 'Which nodes to show',
  mapLegend: 'Status',
  filter: { shipped: 'Shipped only', all: 'All', future: 'Future only' },
  status: { shipped: 'Shipped', in_progress: 'In progress', planned: 'Planned', future: 'Future' },
  acceptanceLabel: { owner_pending: 'Awaiting Owner acceptance', fable_verified: 'Verified by Fable on Owner delegation: tests + isolated sandbox', live_pending: 'Awaiting acceptance in a real environment' },
  panel: { horizon: 'Version', why: 'Why it exists', problem: 'Solving now', serves: 'Serves', acceptance: 'Acceptance', layer: 'Layer', stateKey: 'CURRENT_STATE', tickets: 'Tickets', decisions: 'ADR', since: 'Since', dependsOn: 'Builds on', dependents: 'Paves the way for', evidence: 'Evidence' },
}

i18n.addResourceBundle('zh-TW', 'devDocs', zh, true, false)
i18n.addResourceBundle('en', 'devDocs', en, true, false)
// The docs views and i18n/formatters are reached only from here, so their strings stay out of the main chunk.
i18n.addResourceBundle('zh-TW', 'docs', zhDocs, true, false)
i18n.addResourceBundle('en', 'docs', enDocs, true, false)
i18n.addResourceBundle('zh-TW', 'knowledge', zhKnowledge, true, false)
i18n.addResourceBundle('en', 'knowledge', enKnowledge, true, false)
