// node has no chrome.i18n: serve the zh_TW messages the way Chrome does ($1..$9 substitutions, "$$" = "$").
import { readFileSync } from 'node:fs';

export function loadMessages(locale) {
  return JSON.parse(readFileSync(new URL(`../_locales/${locale}/messages.json`, import.meta.url), 'utf8'));
}

export function getMessageFrom(messages) {
  return (key, subs = []) => {
    const m = messages[key]?.message;
    if (m == null) return '';
    return m.replace(/\$(\$|[1-9])/g, (_, d) => (d === '$' ? '$' : subs[Number(d) - 1] ?? ''));
  };
}

globalThis.chrome = { ...globalThis.chrome, i18n: { getMessage: getMessageFrom(loadMessages('zh_TW')) } };
