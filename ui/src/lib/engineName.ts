import i18n from '../i18n'

/** Model names the runtime fills in when the service picks the model itself. */
const PLACEHOLDER_MODELS = new Set(['codex-default'])

/** The name a person knows a model service by; `fallback` (the runtime card label) only when the locale has none. */
export const providerName = (provider: string | null | undefined, fallback?: string): string =>
  provider ? i18n.t(`common:engine.${provider}`, { defaultValue: fallback || provider }) : ''

export const modelName = (model: string | null | undefined): string =>
  model && !PLACEHOLDER_MODELS.has(model) ? model : ''

export const engineName = (provider: string | null | undefined, model: string | null | undefined, sep = ' · '): string =>
  [providerName(provider), modelName(model)].filter(Boolean).join(sep)
