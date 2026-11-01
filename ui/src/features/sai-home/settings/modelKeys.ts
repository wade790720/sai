import { runtimeSaveProviderKeys } from '../../../lib/runtimeApi'

/** The key slots the runtime accepts (sai/models/provider_keys.py allowlist). */
export const KEY_IDS = ['anthropic', 'openai', 'qwen', 'groq', 'kimi', 'nvidia', 'cerebras'] as const

/** PROVIDERS-FREE-TIER-001: free-tier slots whose row says where the data goes. */
export const DATA_NOTE_IDS: readonly string[] = ['nvidia', 'cerebras']
export type KeyId = (typeof KEY_IDS)[number]

export const isKeyId = (id: string): id is KeyId => (KEY_IDS as readonly string[]).includes(id)

/** Same path as ProviderControl: the key goes only to the local runtime, never to browser storage or logs. */
export async function saveModelKey(id: KeyId, value: string): Promise<boolean> {
  const res = await runtimeSaveProviderKeys({ [id]: value.trim() })
  return res.written.includes(id)
}
