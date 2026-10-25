import i18n from '../../i18n'

/**
 * Strings of the dev-only docs portal. They are added when the portal loads,
 * so a production build carries none of them (DEV-DOCS-PORTAL-001).
 */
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
  specGraph: 'SPEC 架構圖',
  devTable: '開發中的節點與票',
  devEmpty: '目前沒有開發中的節點。',
  devCols: { node: '節點', tickets: '票' },
  badge: { pending: '待驗收', prototype: '原型' },
  mapTitle: 'Roadmap 架構地圖',
  mapMissing: 'docs bundle 裡沒有 ROADMAP v2。請重跑 build_docs_bundle.py。',
  mapFilter: '顯示哪些節點',
  mapLegend: '狀態',
  filter: { shipped: '只看已完善', all: '全部', future: '只看未來' },
  status: { shipped: '已完善', in_progress: '開發中', planned: '規劃中', future: '未來' },
  panel: { layer: '層', stateKey: 'CURRENT_STATE', tickets: '票', decisions: 'ADR', since: '起始', dependsOn: '相依', dependents: '被相依', evidence: '證據' },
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
  specGraph: 'SPEC architecture graph',
  devTable: 'Nodes in progress and their tickets',
  devEmpty: 'No node is in progress.',
  devCols: { node: 'Node', tickets: 'Tickets' },
  badge: { pending: 'Awaiting acceptance', prototype: 'Prototype' },
  mapTitle: 'Roadmap architecture map',
  mapMissing: 'The docs bundle has no ROADMAP v2. Run build_docs_bundle.py again.',
  mapFilter: 'Which nodes to show',
  mapLegend: 'Status',
  filter: { shipped: 'Shipped only', all: 'All', future: 'Future only' },
  status: { shipped: 'Shipped', in_progress: 'In progress', planned: 'Planned', future: 'Future' },
  panel: { layer: 'Layer', stateKey: 'CURRENT_STATE', tickets: 'Tickets', decisions: 'ADR', since: 'Since', dependsOn: 'Depends on', dependents: 'Needed by', evidence: 'Evidence' },
}

i18n.addResourceBundle('zh-TW', 'devDocs', zh, true, false)
i18n.addResourceBundle('en', 'devDocs', en, true, false)
