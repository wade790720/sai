/** Joins class names; skips the empty ones. */
export const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(' ')

/**
 * Where an open list, dialog or tooltip is drawn. The theme tokens live on .v84-workspace, so a layer
 * drawn on document.body would lose the theme (and stay dark in the light theme).
 */
export const layerRoot = (): HTMLElement => document.querySelector<HTMLElement>('.v84-workspace') ?? document.body
