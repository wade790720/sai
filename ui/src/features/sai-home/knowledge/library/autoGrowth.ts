/** Why auto growth waits, skipped a source or did not finish it. `until` is when Sai tries again. */
export function autoGrowthReason(t: (key: string, options?: Record<string, unknown>) => string, language: string,
  { reason, until }: { reason: string; until: string | null }): string {
  const text = t(`autoGrowth.reason.${reason}`, { defaultValue: t('autoGrowth.reason.other') })
  return until
    ? `${text}${t('autoGrowth.until', { time: new Date(until).toLocaleString(language, { dateStyle: 'short', timeStyle: 'short' }) })}`
    : text
}
