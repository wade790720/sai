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
}
const en: typeof zh = {
  toc: 'Docs contents',
  home: 'Home',
  handbook: 'Handbook',
  reference: 'Canonical sources',
  devOnly: 'Development only · read-only',
}

i18n.addResourceBundle('zh-TW', 'devDocs', zh, true, false)
i18n.addResourceBundle('en', 'devDocs', en, true, false)
