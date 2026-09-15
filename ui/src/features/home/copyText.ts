/**
 * Copy text to the clipboard, with a fallback (UI-HCI-002).
 *
 * The async Clipboard API is not always available: it needs a secure context
 * and permission, and some embedded browsers reject it outright
 * (NotAllowedError) — observed in this project's own preview browser. A copy
 * button that silently does nothing is the same defect class as the delete
 * confirm that never appeared, so the older execCommand path is kept as a
 * fallback and the caller is told whether it actually worked.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    // fall through
  }

  try {
    const el = document.createElement('textarea')
    el.value = text
    // Off-screen but still selectable; `readonly` stops a mobile keyboard.
    el.setAttribute('readonly', '')
    el.style.position = 'fixed'
    el.style.top = '-1000px'
    el.style.opacity = '0'
    document.body.appendChild(el)
    el.select()
    el.setSelectionRange(0, el.value.length)
    const ok = document.execCommand('copy')
    document.body.removeChild(el)
    return ok
  } catch {
    return false
  }
}
