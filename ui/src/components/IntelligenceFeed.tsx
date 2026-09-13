import { AnimatePresence, motion } from 'framer-motion'
import type { Decision, ModelInfo, ModuleInfo, SaiEvent } from '../types/sai'
import { DemoBadge } from './DemoBadge'

interface IntelligenceFeedProps {
  events: SaiEvent[]
  decision: Decision
  model: ModelInfo
  module: ModuleInfo
}

export function IntelligenceFeed({ events, decision, model, module }: IntelligenceFeedProps) {
  return (
    <aside className="hidden h-full w-[280px] shrink-0 flex-col border-l border-sai-border bg-sai-surface md:flex xl:w-[320px]">
      <div className="flex-1 overflow-y-auto px-4 py-3">
        <div className="mb-3 flex items-center justify-between gap-2">
          <SectionTitle>Activity</SectionTitle>
          <DemoBadge />
        </div>
        <div className="relative mt-2 space-y-0 pl-3">
          <div className="absolute bottom-1 left-[3px] top-1 w-px bg-white/[0.06]" />
          <AnimatePresence initial={false}>
            {events.slice(0, 12).map((event) => (
              <motion.div
                key={event.id}
                initial={{ opacity: 0, y: -6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.25 }}
                className="relative mb-3 pl-3"
              >
                <span className="absolute left-[-1px] top-1.5 h-1.5 w-1.5 rounded-full bg-sai-muted" />
                <div className="font-mono text-[11px] text-sai-muted">{event.timestamp}</div>
                <div className="mt-0.5 text-[13px] leading-snug text-sai-secondary">
                  {event.label}
                </div>
              </motion.div>
            ))}
          </AnimatePresence>
        </div>

        <div className="mt-4 border-t border-sai-border pt-3">
          <DecisionPanel decision={decision} />
        </div>

        <div className="mt-4 border-t border-sai-border pt-3">
          <SectionTitle>Model</SectionTitle>
          <div className="mt-2">
            <div className="text-[13px] text-sai-text">{model.name}</div>
            <div className="mt-0.5 text-[12px] text-sai-secondary">{model.role}</div>
            <div className="mt-2 font-mono text-[11px] uppercase tracking-[0.12em] text-sai-muted">
              Provider · {model.provider} · Demo
            </div>
          </div>
        </div>

        <div className="mt-4 border-t border-sai-border pt-3">
          <SectionTitle>Selected Module</SectionTitle>
          <div className="mt-2">
            <div className="text-[13px] text-sai-text">{module.title}</div>
            <p className="mt-1.5 text-[13px] leading-relaxed text-sai-secondary">
              {module.summary}
            </p>
            <ul className="mt-2 space-y-1">
              {module.details.map((d) => (
                <li key={d} className="text-[12px] text-sai-muted">
                  · {d}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </aside>
  )
}

export function DecisionPanel({ decision }: { decision: Decision }) {
  return (
    <div>
      <SectionTitle>Current Decision</SectionTitle>
      <p className="mt-2 text-[13px] leading-relaxed text-sai-text">"{decision.message}"</p>
      <div className="mt-3 space-y-1.5 font-mono text-[11px] uppercase tracking-[0.12em]">
        <div className="flex justify-between text-sai-muted">
          <span>Confidence</span>
          <span className="text-sai-secondary">
            {Math.round(decision.confidence * 100)}% · 模擬
          </span>
        </div>
        <div className="flex justify-between text-sai-muted">
          <span>Interruption</span>
          <span className="text-sai-accent">{decision.interruption.replaceAll('_', ' ')}</span>
        </div>
      </div>
    </div>
  )
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return (
    <h2 className="font-mono text-[11px] uppercase tracking-[0.16em] text-sai-muted">
      {children}
    </h2>
  )
}
