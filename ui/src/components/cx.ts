/** Joins class names; skips the empty ones. */
export const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(' ')

/**
 * Where an open list, dialog or tooltip is drawn. The theme tokens live on .v84-workspace, so a layer
 * drawn on document.body would lose the theme (and stay dark in the light theme).
 */
export const layerRoot = (): HTMLElement => document.querySelector<HTMLElement>('.v84-workspace') ?? document.body

/**
 * True when motion should be reduced for this element: the system setting, or Sai's own 「減少動態」 switch, which
 * puts the class `rm` on the workspace root (or an ancestor).
 */
export const prefersStill = (el: Element | null | undefined): boolean =>
  Boolean(el?.closest('.rm')) || (typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches)
