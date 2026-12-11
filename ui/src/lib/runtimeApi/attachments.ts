import { noteRuntimeReachable, noteRuntimeUnreachable } from '../runtimeConnection'
import { type AttachmentReceipt, filenameHeader } from '../../features/home/attachments/model'
import { fetchJson, getRuntimeApiBase, httpError } from './http'

/** Raw bytes to the local runtime: stored, not read (reading is the chat turn). */
export async function runtimeUploadAttachment(file: Blob, name: string, signal?: AbortSignal): Promise<AttachmentReceipt> {
  let res: Response
  try {
    res = await fetch(`${getRuntimeApiBase()}/v1/attachments`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream', 'X-Sai-Filename': filenameHeader(name) },
      body: file,
      signal,
    })
  } catch (err) {
    noteRuntimeUnreachable()
    throw err
  }
  noteRuntimeReachable()
  if (!res.ok) throw await httpError(res)
  return ((await res.json()) as { attachment: AttachmentReceipt }).attachment
}

export async function runtimeAttachment(id: string): Promise<AttachmentReceipt> {
  return (await fetchJson<{ attachment: AttachmentReceipt }>(`/v1/attachments/${encodeURIComponent(id)}`)).attachment
}

export async function runtimeDeleteAttachment(id: string): Promise<void> {
  await fetchJson(`/v1/attachments/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

/** A sanitized server thumbnail (never the uploaded bytes) as a Blob. */
export async function runtimeAttachmentPreview(id: string, signal?: AbortSignal): Promise<Blob> {
  const res = await fetch(`${getRuntimeApiBase()}/v1/attachments/${encodeURIComponent(id)}/preview`, { signal })
  if (!res.ok) throw await httpError(res)
  return res.blob()
}
