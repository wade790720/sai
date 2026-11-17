import { Check, Copy } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../components/Button'
import { Tooltip } from '../../components/Tooltip'
import { copyText } from './copyText'

/**
 * Fenced code inside an assistant response (UI-HCI-002).
 *
 * Correct rendering over colourful rendering: whitespace preserved, monospace,
 * its own horizontal scroller so a long line can never widen the conversation
 * panel, plus the language label and a copy action. No syntax-highlighting
 * framework — none is in the project and one is not worth the weight here.
 */
export function CodeBlock({ code, language }: { code: string; language?: string }) {
  const { t } = useTranslation('home')
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (!copied) return
    const id = setTimeout(() => setCopied(false), 1600)
    return () => clearTimeout(id)
  }, [copied])

  const copy = useCallback(async () => {
    if (await copyText(code)) setCopied(true)
  }, [code])

  return (
    <div className="sai-code">
      <div className="sai-code__head">
        <span className="sai-code__lang">{language || t('code.plain')}</span>
        <Tooltip label={t('actions.copyCode')}>
          <Button variant="text" onClick={() => void copy()} aria-label={t('actions.copyCode')}>
            {copied ? <Check size={12} strokeWidth={2.2} aria-hidden /> : <Copy size={12} strokeWidth={1.8} aria-hidden />}
            {copied ? t('actions.copied') : t('actions.copy')}
          </Button>
        </Tooltip>
      </div>
      <pre className="sai-code__body">
        <code>{code}</code>
      </pre>
    </div>
  )
}
