import { useTranslation } from 'react-i18next'

export function KnowledgeLegend() {
  const { t } = useTranslation('knowledge')
  return (
    <details className="ku-legend">
      <summary>{t('visualSemantics')}</summary>
      <ul>
        <li>
          <strong>{t('legend.cluster')}</strong>
        </li>
        <li>
          <strong>{t('legend.distance')}</strong>
        </li>
        <li>
          <strong>{t('legend.nodeSize')}</strong>
        </li>
        <li>
          <strong>{t('legend.solidEdge')}</strong>
        </li>
        <li>
          <strong>{t('legend.dashed')}</strong>
        </li>
        <li>
          <strong>{t('legend.dimmed')}</strong>
        </li>
        <li>
          <strong>{t('legend.hybrid')}</strong>
        </li>
      </ul>
    </details>
  )
}
