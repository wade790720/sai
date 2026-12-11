import { fetchJson } from './http'

export type DriveImport = { external_id: string; title: string; mime_type: string; run_id: string; staged_at: string | null; active: boolean }
export type DriveStatus = { configured: boolean; picker_configured: boolean; connected: boolean; imports: DriveImport[] }
export type DrivePickerSession = { oauth_token: string; developer_key: string; app_id: string }
export type DriveImportResult = { file_id: string; title: string; status: 'STAGED' | 'UNCHANGED' | string; run_id: string | null }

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

/** Stages one picked file. It grows no Knowledge until the person activates it. */
export async function runtimeDriveImport(fileId: string): Promise<DriveImportResult> {
  return (await fetchJson<{ import: DriveImportResult }>('/v1/connectors/gdrive/import', { method: 'POST', body: JSON.stringify({ file_id: fileId }) })).import
}

export async function runtimeDriveDisconnect(): Promise<{ revoked: boolean }> {
  return fetchJson<{ revoked: boolean }>('/v1/connectors/gdrive/connection', { method: 'DELETE' })
}

/** The person's Activate: a staged run becomes Workspace Knowledge (existing MVP-003 route). */
export async function runtimeActivateStaged(runId: string): Promise<void> {
  await fetchJson(`/v1/knowledge/${encodeURIComponent(runId)}/activate`, { method: 'POST', body: '{}' })
}
