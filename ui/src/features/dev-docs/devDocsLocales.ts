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
}

i18n.addResourceBundle('zh-TW', 'devDocs', zh, true, false)
i18n.addResourceBundle('en', 'devDocs', en, true, false)
