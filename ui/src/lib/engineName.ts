import i18n from '../i18n'

/** Model names the runtime fills in when the service picks the model itself. */
const PLACEHOLDER_MODELS = new Set(['codex-default'])

export const LOCAL = 'local_openai_compatible'

export const modelName = (model: string | null | undefined): string =>
  model && !PLACEHOLDER_MODELS.has(model) ? model : ''

/** The name a person knows a model service by; `fallback` (the runtime card label) only when the locale has none.
 *  A local engine uses the model the person set, as `名稱（本機）`, or `本機模型` when that model is empty. */
export const providerName = (provider: string | null | undefined, fallback?: string, model?: string | null): string => {
  if (!provider) return ''
  if (provider === LOCAL) {
    const named = modelName(model)
    return named ? i18n.t('common:engine.localNamed', { name: named }) : i18n.t('common:engine.local_openai_compatible')
  }
  return i18n.t(`common:engine.${provider}`, { defaultValue: fallback || provider })
}

export const engineName = (provider: string | null | undefined, model: string | null | undefined, sep = ' · '): string =>
  provider === LOCAL
    ? providerName(provider, undefined, model)
    : [providerName(provider), modelName(model)].filter(Boolean).join(sep)
