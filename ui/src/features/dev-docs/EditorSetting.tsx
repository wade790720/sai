import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Select } from '../../components/Listbox'
import { EDITOR_SCHEMES, editorScheme, setEditorScheme } from './editor'
import './devDocsLocales'

/** Settings > Development: which editor "在編輯器開啟" opens (dev build only). */
export function EditorSetting() {
  const { t } = useTranslation('devDocs')
  const [scheme, setScheme] = useState(editorScheme)
  return (
    <section aria-labelledby="sn-set-dev">
      <h2 id="sn-set-dev">{t('devSection')}</h2>
      <p>{t('editorLead')}</p>
      <div className="sn-set-row">
        <div>
          <b>{t('editor')}</b>
          <span>{t('editorHint')}</span>
        </div>
        <Select label={t('editor')} value={scheme} options={EDITOR_SCHEMES.map((s) => ({ value: s, label: s }))} onChange={(v) => { setEditorScheme(v); setScheme(editorScheme()) }} />
      </div>
    </section>
  )
}
