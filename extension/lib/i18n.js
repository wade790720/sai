// Text for people comes from _locales (zh_TW default, en). Chrome picks the one matching its UI language,
// the same rule Sai uses for its own first language. A missing key shows the key, so a gap is visible.
export const t = (key, ...subs) => globalThis.chrome?.i18n?.getMessage(key, subs.map(String)) || key;

// <x data-i18n="key"> gets its text; data-i18n-placeholder sets the placeholder.
export function localize(doc = document) {
  doc.documentElement.lang = t('htmlLang');
  for (const n of doc.querySelectorAll('[data-i18n]')) n.textContent = t(n.dataset.i18n);
  for (const n of doc.querySelectorAll('[data-i18n-placeholder]')) n.placeholder = t(n.dataset.i18nPlaceholder);
}
