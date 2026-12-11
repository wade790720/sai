import { fetchJson } from './http'

export type CaptureStatus = { paired: boolean; workspace_label?: string | null; paired_at?: string | null }
export type CapturePairCode = { code: string; expires_at?: string | null; expires_in?: number | null }

export async function runtimeCaptureStatus(): Promise<CaptureStatus> {
  const data = await fetchJson<{ ok: boolean } & CaptureStatus>('/v1/capture/status')
  return { paired: Boolean(data.paired), workspace_label: data.workspace_label ?? null, paired_at: data.paired_at ?? null }
}

/** A one-time 6-digit code, valid 5 minutes (person action; allowed-origin guard). */
export async function runtimeCapturePair(): Promise<CapturePairCode> {
  return fetchJson<{ ok: boolean } & CapturePairCode>('/v1/capture/pair', { method: 'POST', body: '{}' })
}

export async function runtimeCaptureUnpair(): Promise<void> {
  await fetchJson('/v1/capture/pair', { method: 'DELETE' })
}
