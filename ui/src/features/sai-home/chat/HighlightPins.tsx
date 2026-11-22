import { useTranslation } from 'react-i18next'
import { IconButton } from '../../../components/IconButton'
import type { ChatExcerpt } from '../highlight/useChatHighlights'

export interface PinHandlers {
  enter: (id: string, el: HTMLElement) => void
  leave: () => void
  open: (id: string, el: HTMLElement) => void
}

/** The margin pins of one message's saved highlights. */
export function HighlightPins({ list, on }: { list: readonly ChatExcerpt[]; on: PinHandlers }) {
  const { t } = useTranslation('saiHighlight')
  return (
    <div className="sn-hl-pins">
      {list.map((ex) => (
        <IconButton
          key={ex.id}
          className={`pin i-${ex.intent.toLowerCase()}`}
          label={t('pin.label', { quote: ex.quote.slice(0, 60) })}
          onMouseEnter={(ev) => on.enter(ex.id, ev.currentTarget)}
          onMouseLeave={on.leave}
          onFocus={(ev) => on.enter(ex.id, ev.currentTarget)}
          onBlur={on.leave}
          onClick={(ev) => on.open(ex.id, ev.currentTarget)}
        >
          <span className="pin-mark" aria-hidden />
        </IconButton>
      ))}
    </div>
  )
}
