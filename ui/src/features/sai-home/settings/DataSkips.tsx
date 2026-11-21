import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeDataSkips } from '../../../lib/runtimeApi'

/** Stores of "your data" with rows Sai could not read. Nothing renders only when the check answered and every count is 0. */
export function DataSkips() {
  const { t } = useTranslation('saiSetup')
  const [{ skipped, kept }, setSkips] = useState<{ skipped: Record<string, number>; kept: Record<string, string> }>({ skipped: {}, kept: {} })
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    runtimeDataSkips().then((next) => { if (alive) setSkips(next) }).catch(() => { if (alive) setFailed(true) })
    return () => { alive = false }
  }, [])

  const stores = Object.entries(skipped).filter(([, count]) => count > 0)
  if (stores.length === 0 && !failed) return null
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
      </ul>
    </section>
  )
}
