import { useTranslation } from 'react-i18next'
import type { SelfDocItem } from '../../../lib/runtimeApi'
import { localDate } from './model'
import { importOrigin } from './review'

/** When Sai wrote the item down, and the import it came from. The confidence number is never shown (a count is not confidence). */
export function ItemOrigin({ item }: { item: SelfDocItem }) {
  const { t } = useTranslation('saiSelf')
  const from = importOrigin(item)
  return (
    <p className="sn-g-meta sn-self-ev">
      {from && `${from.month ? t('review.fromInstagramMonth', { month: from.month }) : t('review.fromInstagram')} · `}
      {item.created_at && t('review.createdAt', { date: localDate(item.created_at) })}
    </p>
  )
}
