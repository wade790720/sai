import i18n from '../i18n'

/** Model names the runtime fills in when the service picks the model itself. */
const PLACEHOLDER_MODELS = new Set(['codex-default'])

/** The service a person sets up under any name. It can run on this computer or on another one. */
const CUSTOM = 'local_openai_compatible'

export const modelName = (model: string | null | undefined): string =>
  model && !PLACEHOLDER_MODELS.has(model) ? model : ''

/** The name a person knows a model service by; `fallback` (the runtime card label) only when the locale has none.
 *  A custom service goes by the model the person set. Only `local`, which the runtime reads from the host, adds 本機;
 *  a result stored without it says nothing about where the text went. */
export const providerName = (provider: string | null | undefined, fallback?: string, model?: string | null, local?: boolean | null): string => {
  if (!provider) return ''
  if (provider === CUSTOM) {
    const named = modelName(model)
    if (!local) return named || i18n.t('common:engine.custom')
    return named ? i18n.t('common:engine.localNamed', { name: named }) : i18n.t('common:engine.local_openai_compatible')
  }
  return i18n.t(`common:engine.${provider}`, { defaultValue: fallback || provider })
}

/** The service a standing grant, or its preview, sends to. */
export const grantEngine = (grant: { provider: string | null; chains: { growth: string[]; refine: string[] } | null; local?: boolean }): string =>
  providerName(grant.provider, undefined, grant.chains?.growth[0] || grant.chains?.refine[0], grant.local)

export const engineName = (provider: string | null | undefined, model: string | null | undefined, local?: boolean | null, sep = ' · '): string =>
  provider === CUSTOM
    ? providerName(provider, undefined, model, local)
    : [providerName(provider), modelName(model)].filter(Boolean).join(sep)

/** The model alone, where the line does not name its service. */
export const shortName = (provider: string, model: string, local?: boolean): string =>
  provider === CUSTOM ? providerName(provider, undefined, model, local) : modelName(model)

/** What a consent says first: whether the text leaves this computer. Without the runtime's word it leaves. */
export const whereTo = (local?: boolean | null): string => i18n.t(local ? 'common:egress.local' : 'common:egress.leaves')
