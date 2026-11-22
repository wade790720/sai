export const t = (key, ...subs) => globalThis.chrome?.i18n?.getMessage(key, subs.map(String)) || key;

export function localize(doc = document) {
  doc.documentElement.lang = t('htmlLang');
  for (const n of doc.querySelectorAll('[data-i18n]')) n.textContent = t(n.dataset.i18n);
  for (const n of doc.querySelectorAll('[data-i18n-placeholder]')) n.placeholder = t(n.dataset.i18nPlaceholder);
}
