import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { SourceRef } from '../docs/types'
import { absPath, editorHref } from './editor'
import './devDocsLocales'

export function SourceActions({ source }: { source: SourceRef }) {
  const { t } = useTranslation('devDocs')
  const [copied, setCopied] = useState(false)
  const path = absPath(source.source_path)
  const copy = () => {
    void navigator.clipboard?.writeText(path).then(() => {
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    }, () => undefined)
  }
  return (
    <span className="sn-docs__src">
      <a href={editorHref(source)} title={`${path}:${source.line}`} data-editor-link>{t('openInEditor')}</a>
      <button type="button" onClick={copy} title={path}>{copied ? t('copied') : t('copyPath')}</button>
    </span>
  )
}
