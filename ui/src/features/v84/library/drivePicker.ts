import type { DrivePickerSession } from '../../../lib/runtimeApi'

/** What the first version reads (Owner decision, ADR-072). */
const MIME_TYPES = 'application/vnd.google-apps.document,application/pdf,text/plain,text/markdown'

export type DriveFile = { id: string; name: string }
type PickerResult = { action: string; docs?: DriveFile[] }
interface PickerBuilder {
  addView(v: unknown): PickerBuilder
  enableFeature(f: unknown): PickerBuilder
  setOAuthToken(t: string): PickerBuilder
  setDeveloperKey(k: string): PickerBuilder
  setAppId(id: string): PickerBuilder
  setCallback(cb: (r: PickerResult) => void): PickerBuilder
  build(): { setVisible(v: boolean): void }
}
type PickerNs = {
  PickerBuilder: new () => PickerBuilder
  DocsView: new () => { setMimeTypes(m: string): unknown }
  Feature: { MULTISELECT_ENABLED: unknown }
  Action: { PICKED: string }
}
type GoogleWindow = Window & {
  gapi?: { load(name: string, opts: { callback: () => void; onerror: () => void }): void }
  google?: { picker: PickerNs }
}

let pickerScript: Promise<PickerNs> | null = null
/** Google Picker is browser-only JS; loaded the first time the person picks. */
export function loadPicker(): Promise<PickerNs> {
  pickerScript ??= new Promise<PickerNs>((resolve, reject) => {
    const w = window as GoogleWindow
    const fail = () => { pickerScript = null; reject(new Error('picker_load')) }
    const script = document.createElement('script')
    script.src = 'https://apis.google.com/js/api.js'
    script.async = true
    script.onload = () => w.gapi?.load('picker', { callback: () => (w.google ? resolve(w.google.picker) : fail()), onerror: fail })
    script.onerror = fail
    document.head.appendChild(script)
  })
  return pickerScript
}

export function openPicker(ns: PickerNs, session: DrivePickerSession, onPicked: (files: DriveFile[]) => void) {
  const view = new ns.DocsView()
  view.setMimeTypes(MIME_TYPES)
  new ns.PickerBuilder()
    .addView(view)
    .enableFeature(ns.Feature.MULTISELECT_ENABLED)
    .setOAuthToken(session.oauth_token)
    .setDeveloperKey(session.developer_key)
    .setAppId(session.app_id)
    .setCallback((r) => { if (r.action === ns.Action.PICKED) onPicked(r.docs ?? []) })
    .build()
    .setVisible(true)
}
