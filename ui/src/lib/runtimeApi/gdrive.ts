import { fetchJson } from './http'

/** active; off: the person turned it off; personal: the person called its bytes Personal; deleted: deleted in the Library; staged: the import stopped before it was in use; the next start finishes it. */
export type DriveState = 'active' | 'off' | 'personal' | 'deleted' | 'staged'
export type DriveStatus = { configured: boolean; picker_configured: boolean; connected: boolean }
export type DrivePickerSession = { oauth_token: string; developer_key: string; app_id: string; consent: string | null }
/** `revision_of`: the version before this one. `same_as_off`: it is off only because another file with its bytes is. */
export type DriveImportResult = { file_id: string; title: string; status: 'STAGED' | 'UNCHANGED' | string; run_id: string | null; revision_of?: string | null; same_as_off?: boolean; state: DriveState; active: boolean; activated: boolean }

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

/** Imports one picked file. It is active on arrival; a file the person turned off stays off. `activated`: this call put it in use. `consent`: the one of the picker session, so a file that waits for others keeps the consent it was picked under. */
export async function runtimeDriveImport(fileId: string, consent: string | null): Promise<DriveImportResult> {
  return (await fetchJson<{ import: DriveImportResult }>('/v1/connectors/gdrive/import', { method: 'POST', body: JSON.stringify({ file_id: fileId, consent }) })).import
}

export async function runtimeDriveDisconnect(): Promise<{ revoked: boolean }> {
  return fetchJson<{ revoked: boolean }>('/v1/connectors/gdrive/connection', { method: 'DELETE' })
}

/** Puts one source in use: one the person turned off, or one that was not taken into use when it arrived. */
export async function runtimeActivateStaged(runId: string): Promise<void> {
  await fetchJson(`/v1/knowledge/${encodeURIComponent(runId)}/activate`, { method: 'POST', body: '{}' })
}
