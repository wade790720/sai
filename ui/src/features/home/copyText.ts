/**
 * Copy text to the clipboard (UI-HCI-002); resolves whether the copy worked.
 * The async Clipboard API needs a secure context and permission, and some
 * embedded browsers reject it with NotAllowedError, so the older execCommand
 * path stays as a fallback.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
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
