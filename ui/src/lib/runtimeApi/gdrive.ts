import { fetchJson } from './http'

/** active; off: the person turned it off; deleted: deleted in the Library; staged: the import stopped before it was in use; the next start finishes it. */
export type DriveState = 'active' | 'off' | 'deleted' | 'staged'
export type DriveImport = { external_id: string; title: string; mime_type: string; run_id: string; staged_at: string | null; state: DriveState; active: boolean }
export type DriveStatus = { configured: boolean; picker_configured: boolean; connected: boolean; imports: DriveImport[] }
export type DrivePickerSession = { oauth_token: string; developer_key: string; app_id: string }
export type DriveImportResult = { file_id: string; title: string; status: 'STAGED' | 'UNCHANGED' | string; run_id: string | null; state: DriveState; active: boolean; activated: boolean }

export async function runtimeDriveStatus(): Promise<DriveStatus> {
  return fetchJson<{ ok: boolean } & DriveStatus>('/v1/connectors/gdrive/status')
}

/** The Google consent URL; the runtime keeps the PKCE verifier and the one-time state. */
export async function runtimeDriveConnect(): Promise<string> {
  return (await fetchJson<{ auth_url: string }>('/v1/connectors/gdrive/connect', { method: 'POST', body: '{}' })).auth_url
}

/** A short-lived drive.file access token for Google Picker only. Never stored. */
export async function runtimeDrivePicker(): Promise<DrivePickerSession> {
  return fetchJson<{ ok: boolean } & DrivePickerSession>('/v1/connectors/gdrive/picker', { method: 'POST', body: '{}' })
}

/** Imports one picked file. It is active on arrival; picking a file the person turned off turns it on again. `activated`: this call turned something on. */
export async function runtimeDriveImport(fileId: string): Promise<DriveImportResult> {
  return (await fetchJson<{ import: DriveImportResult }>('/v1/connectors/gdrive/import', { method: 'POST', body: JSON.stringify({ file_id: fileId }) })).import
}

/** The person turns one Drive file off: it leaves the Library, answers and refining. */
export async function runtimeDriveDeactivate(runId: string): Promise<void> {
  await fetchJson('/v1/connectors/gdrive/deactivate', { method: 'POST', body: JSON.stringify({ run_id: runId }) })
}

export async function runtimeDriveDisconnect(): Promise<{ revoked: boolean }> {
  return fetchJson<{ revoked: boolean }>('/v1/connectors/gdrive/connection', { method: 'DELETE' })
}

/** Puts one source in use: one the person turned off, or one that was not taken into use when it arrived. */
export async function runtimeActivateStaged(runId: string): Promise<void> {
  await fetchJson(`/v1/knowledge/${encodeURIComponent(runId)}/activate`, { method: 'POST', body: '{}' })
}
