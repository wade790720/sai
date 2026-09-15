import { SaiCore } from './SaiCore'
import type { SaiCoreState } from './coreStateParams'

const STATES: { state: SaiCoreState; label: string; caption: string }[] = [
  { state: 'idle', label: 'Idle', caption: 'Quiet. Present. Ready.' },
  { state: 'reasoning', label: 'Reasoning', caption: 'Thinking. Connecting ideas.' },
  { state: 'using_context', label: 'Using Context', caption: 'Drawing from what matters.' },
  { state: 'outcome', label: 'Outcome / Learning', caption: 'New understanding emerges.' },
  { state: 'needs_approval', label: 'Needs Approval', caption: 'Your judgment matters.' },
]

/** Dev-only side-by-side of every Core state. Not linked from the product. */
export function CoreStatesPreview() {
  return (
    <div className="sai-core-preview">
      {STATES.map(({ state, label, caption }, i) => (
        <div key={state} className="sai-core-preview__cell">
          <div className="sai-core-preview__index">{String(i + 1).padStart(2, '0')}</div>
          <div className="sai-core-preview__label">{label}</div>
          <div className="sai-core-preview__caption">{caption}</div>
          <div className="sai-core-preview__orb">
            <SaiCore state={state} className="sai-presence__canvas" />
          </div>
        </div>
      ))}
    </div>
  )
}
