import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { runtimeDataSkips } from '../../../lib/runtimeApi'

// shortcut: a dismissed copy is remembered in this browser only, so another browser shows it once more; move to the runtime if that matters.
const DISMISSED = 'sai.dataSkips.dismissedKept'

function readDismissed(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(DISMISSED) ?? '[]')
    return Array.isArray(value) ? value.filter((p): p is string => typeof p === 'string') : []
  } catch { return [] }
}

/** Stores of "your data" with rows Sai could not read, and copies kept aside from an earlier start until the Owner dismisses them.
 * Nothing renders only when the check answered, every count is 0 and no copy is left to point at. */
export function DataSkips() {
  const { t } = useTranslation('saiSetup')
  const [{ skipped, kept }, setSkips] = useState<{ skipped: Record<string, number>; kept: Record<string, string> }>({ skipped: {}, kept: {} })
  const [failed, setFailed] = useState(false)
  const [dismissed, setDismissed] = useState(readDismissed)

  useEffect(() => {
    let alive = true
    runtimeDataSkips().then((next) => { if (alive) setSkips(next) }).catch(() => { if (alive) setFailed(true) })
    return () => { alive = false }
  }, [])

  const stores = Object.entries(skipped).filter(([, count]) => count > 0)
  const earlier = Object.entries(kept).filter(([store, path]) => !skipped[store] && !dismissed.includes(path))
  const dismiss = (path: string) => {
    const next = [...dismissed, path]
    setDismissed(next)
    try { localStorage.setItem(DISMISSED, JSON.stringify(next)) } catch { /* the line comes back next time; nothing is lost */ }
  }
  if (stores.length === 0 && earlier.length === 0 && !failed) return null
  return (
    <section aria-labelledby="sn-set-skips" data-testid="data-skips">
      <h2 id="sn-set-skips">{t(failed ? 'dataSkips.failedTitle' : 'dataSkips.title')}</h2>
      <p>{t(failed ? 'dataSkips.failed' : 'dataSkips.lead')}</p>
      <ul>
        {stores.map(([store, count]) => (
          <li key={store}>
            {t('dataSkips.row', { store: t(`dataSkips.stores.${store}`, { defaultValue: store }), count })}
            {kept[store] && <p>{t('dataSkips.kept', { path: kept[store] })}</p>}
          </li>
        ))}
        {earlier.map(([store, path]) => (
          <li key={store}>
            {t('dataSkips.keptEarlier', { store: t(`dataSkips.stores.${store}`, { defaultValue: store }), path })}
            <Button variant="text" onClick={() => dismiss(path)}>{t('dataSkips.dismiss')}</Button>
          </li>
        ))}
      </ul>
    </section>
  )
}
