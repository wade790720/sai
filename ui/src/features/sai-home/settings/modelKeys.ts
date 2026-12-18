import { runtimeSaveProviderKeys } from '../../../lib/runtimeApi'

export const KEY_IDS = ['anthropic', 'openai', 'qwen', 'groq', 'kimi', 'nvidia', 'cerebras'] as const

/** PROVIDERS-FREE-TIER-001: free-tier slots whose row says where the data goes. */
export const DATA_NOTE_IDS: readonly string[] = ['nvidia', 'cerebras']
export type KeyId = (typeof KEY_IDS)[number]

export const isKeyId = (id: string): id is KeyId => (KEY_IDS as readonly string[]).includes(id)

export async function saveModelKey(id: KeyId, value: string): Promise<boolean> {
  const res = await runtimeSaveProviderKeys({ [id]: value.trim() })
  return res.written.includes(id)
}
