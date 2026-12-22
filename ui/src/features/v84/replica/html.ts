const ENTITY: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }

/** Escapes a value for an HTML string or a double-quoted attribute. */
export const esc = (s: unknown): string => String(s).replace(/[&<>"]/g, (c) => ENTITY[c])
