import { AnimatePresence } from 'framer-motion'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from '../../../components/Link'
import type { StreamMessage } from '../../home/types'
import { AnswerDetail } from './AnswerDetail'
import { Feedback } from './Feedback'

/** The row under an answer: 有用, 沒用 and 詳細. Everything else about how the answer was made is inside 詳細. */
export function UsedLine({ message }: { message: StreamMessage }) {
  const { t } = useTranslation('saiChat')
  const [open, setOpen] = useState(false)
  if (!message.run_id) return null

  return (
    // The detail panel closes on Escape from its own row, so one key press does not close every open panel.
    <div className="sn-chat-used" role="presentation" onKeyDown={(e) => {
      if (e.key !== 'Escape' || !open) return
      setOpen(false)
      e.currentTarget.querySelector<HTMLElement>('[data-why-toggle]')?.focus()
    }}>
      <div className="sn-chat-used-foot">
        {/* SAI-581: a failed turn has no answer to rate. */}
        {message.metadata?.status !== 'error' && <Feedback runId={message.run_id} />}
        <Link variant="quiet" data-why-toggle aria-expanded={open} onClick={() => setOpen((v) => !v)}>
          {open ? t('used.hideDetail') : t('used.detail')}
        </Link>
      </div>
      <AnimatePresence initial={false}>
        {open && <AnswerDetail key="detail" message={message} runId={message.run_id} />}
      </AnimatePresence>
    </div>
  )
}
