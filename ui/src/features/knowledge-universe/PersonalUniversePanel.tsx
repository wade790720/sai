import { useMemo, useState } from 'react'
import type {
  GrowthHistoryItem,
  KnowledgeCandidate,
  PersonalUniverseView,
} from '../../lib/runtimeApi'
import type { PersonalUniverseState } from './usePersonalUniverse'
import './personal-universe.css'

/**
 * The Personal Universe, live.
 *
 * The 3D scene is built from a bundle generated at build time, so it cannot
 * show anything Sai learned five minutes ago. This panel reads the runtime
 * instead — the same universe, the part of it that moves.
 *
 * TWO THINGS THIS DELIBERATELY DOES NOT DO
 * - It does not present Marketing / Psychology / Anthropology as the universe.
 *   They are seed galaxies inside it, and emerging knowledge is allowed to sit
 *   outside all three rather than being forced into one.
 * - It does not make a candidate look like knowledge. Everything grown is
 *   outlined rather than filled, carries its status, and offers the two
 *   actions only a person may take.
 *
 * LIVING-003-LIVE-001 projection rule (defense in depth — API already filters):
 *   Knowledge object ≠ Growth event ≠ Reinforcement record.
 *   REINFORCEMENT / challenge-change rows never appear as Emerging nodes.
 *
 * LIVING-003-LIVE-002: confirming a candidate is not deletion. It is the
 * SAME object moving from Emerging (outline, provisional) into Confirmed
 * (filled, stable) — two sections below, same node id, never recreated.
 * REJECTED is excluded by the API now too (defense in depth stays true).
 */

const COUNT_LABELS: [keyof PersonalUniverseView['totals'], string, string][] = [
  ['concepts_added', '+', 'concepts'],
  ['relations_added', '+', 'relations'],
  ['evidence_added', '+', 'evidence'],
  ['concepts_strengthened', '↑', 'strengthened'],
  ['concepts_challenged', '↘', 'challenged'],
]

/** Growth-event records must never render as Knowledge nodes. */
function isUniverseNode(c: KnowledgeCandidate): boolean {
  if (c.governable === false) return false
  if (c.kind === 'REINFORCEMENT') return false
  if (c.kind === 'EVIDENCE') {
    const stance = String((c.payload || {}).stance || '').toUpperCase()
    if (stance === 'CHALLENGES') return false
  }
  const title = (c.display_title || c.title || '').toLowerCase()
  if (title.startsWith('reinforced:') || title.startsWith('challenged:')) return false
  return c.status !== 'REJECTED'
}

/** `lifecycle` is the API's own answer; `status` is the fallback for a node
 *  read from an older runtime that hasn't shipped the field yet. */
function isConfirmed(c: KnowledgeCandidate): boolean {
  return c.lifecycle ? c.lifecycle === 'CONFIRMED' : c.status === 'CONFIRMED'
}

function nodeLabel(c: KnowledgeCandidate): string {
  return c.display_title || c.title
}

function placementLabel(c: KnowledgeCandidate, galaxies: PersonalUniverseView['universe']['galaxies']): string | null {
  const placement = c.placement
  if (!placement) return null
  if (placement.method === 'assigned' && placement.galaxy_id) {
    return galaxies.find((g) => g.id === placement.galaxy_id)?.label ?? placement.galaxy_id
  }
  return '尚未分類'
}

/**
 * `view`/`events`/`error`/`busy`/`confirm`/`reject` come from
 * `usePersonalUniverse()`, owned by `KnowledgeUniverseApp` and shared with
 * the 3D canvas's runtime-node merge (LIVING-003-LIVE-002B) — this panel no
 * longer fetches on its own, so there is exactly one `/v1/universe` read per
 * page, not one per consumer.
 */
export function PersonalUniversePanel({
  view,
  events,
  error,
  busy,
  confirm,
  reject,
}: PersonalUniverseState) {
  const [selected, setSelected] = useState<KnowledgeCandidate | null>(null)

  const decide = async (id: string, action: 'confirm' | 'reject') => {
    const updated = action === 'confirm' ? await confirm(id) : await reject(id)
    if (updated) setSelected(updated)
  }

  // Rejected + growth-event records are already excluded by the API
  // (LIVING-003-LIVE-002 rule 7); the kind/title checks here are defense in
  // depth against an older runtime, not the primary filter.
  const nodes = useMemo(() => (view?.candidates || []).filter(isUniverseNode), [view])
  const emerging = useMemo(() => nodes.filter((c) => !isConfirmed(c)), [nodes])
  const confirmed = useMemo(() => nodes.filter(isConfirmed), [nodes])

  if (error) {
    return (
      <section className="sai-pu">
        <p className="sai-pu__error">{error}</p>
      </section>
    )
  }
  if (!view) {
    return (
      <section className="sai-pu">
        <p className="sai-pu__muted">讀取中…</p>
      </section>
    )
  }

  const totals = view.totals
  const anyGrowth = COUNT_LABELS.some(([key]) => (totals[key] ?? 0) > 0)

  return (
    <section className="sai-pu">
      <header className="sai-pu__head">
        <p className="sai-pu__eyebrow">{view.universe.id}</p>
        <h2>{view.universe.title}</h2>
        {!view.growth_enabled && (
          <p className="sai-pu__off">
            Live Knowledge Growth 已關閉（config/sai.yaml · growth.enabled）
          </p>
        )}
      </header>

      <div className="sai-pu__galaxies">
        {view.universe.galaxies.map((g) => (
          <span key={g.id} className={`sai-pu__galaxy is-${g.status.toLowerCase()}`}>
            {g.label}
          </span>
        ))}
        <span className="sai-pu__galaxy is-emerging">
          Emerging · {emerging.length}
        </span>
        <span className="sai-pu__galaxy is-confirmed">
          Confirmed · {confirmed.length}
        </span>
      </div>

      {/* Confirming moves a node from here into "Confirmed Knowledge" below —
          same id, filled dot, no more actions. It never just disappears. */}
      <div className="sai-pu__body">
        <div className="sai-pu__col">
          <h3>Emerging Knowledge</h3>
          {emerging.length === 0 ? (
            <p className="sai-pu__muted">
              還沒有長出東西。對話或啟用一個來源之後才會出現。
            </p>
          ) : (
            <ul className="sai-pu__list">
              {emerging.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    className={`sai-pu__node is-${c.status.toLowerCase()} ${
                      selected?.id === c.id ? 'is-open' : ''
                    }`}
                    onClick={() => setSelected(c)}
                  >
                    <span className="sai-pu__node-dot" aria-hidden />
                    <span className="sai-pu__node-title">{nodeLabel(c)}</span>
                    <span className="sai-pu__node-status">{c.status}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="sai-pu__col">
          <h3>Recent Growth</h3>
          {!anyGrowth ? (
            <p className="sai-pu__muted">沒有成長紀錄。</p>
          ) : (
            <ul className="sai-pu__counts">
              {COUNT_LABELS.filter(([key]) => (totals[key] ?? 0) > 0).map(
                ([key, mark, label]) => (
                  <li key={key}>
                    <span className="sai-pu__mark">{mark}</span>
                    <span className="sai-pu__n">{totals[key]}</span>
                    <span>{label}</span>
                  </li>
                ),
              )}
            </ul>
          )}
          <ul className="sai-pu__events">
            {events.slice(0, 8).map((e) => (
              <li key={e.id}>
                <span className="sai-pu__when">{e.recorded_at.slice(0, 16).replace('T', ' ')}</span>
                {e.summary || '成長'}
              </li>
            ))}
          </ul>
        </div>
      </div>

      {/* SCOPE C: filled, stable, stronger presence than a candidate — the
          same node id a person confirmed above, not a second object. */}
      <div className="sai-pu__confirmed">
        <h3>Confirmed Knowledge</h3>
        {confirmed.length === 0 ? (
          <p className="sai-pu__muted">還沒有確認過的知識。</p>
        ) : (
          <ul className="sai-pu__list sai-pu__list--confirmed">
            {confirmed.map((c) => (
              <li key={c.id}>
                <button
                  type="button"
                  className={`sai-pu__node is-confirmed ${selected?.id === c.id ? 'is-open' : ''}`}
                  onClick={() => setSelected(c)}
                >
                  <span className="sai-pu__node-dot" aria-hidden />
                  <span className="sai-pu__node-title">{nodeLabel(c)}</span>
                  <span className="sai-pu__node-status">
                    {placementLabel(c, view.universe.galaxies)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {selected && (
        <CandidateInspector
          candidate={selected}
          galaxies={view.universe.galaxies}
          busy={busy}
          onClose={() => setSelected(null)}
          onDecide={decide}
        />
      )}
    </section>
  )
}

/**
 * What is this, where did it come from, why is it here, and what may I do
 * about it. No editor — the two actions are the only ones a person needs and
 * the only ones Sai is not allowed to take.
 */
function CandidateInspector({
  candidate,
  galaxies,
  busy,
  onClose,
  onDecide,
}: {
  candidate: KnowledgeCandidate
  galaxies: PersonalUniverseView['universe']['galaxies']
  busy: boolean
  onClose: () => void
  onDecide: (id: string, action: 'confirm' | 'reject') => void
}) {
  const provenance = (candidate.provenance || {}) as Record<string, unknown>
  const payload = (candidate.payload || {}) as Record<string, unknown>
  const metadata = (candidate.metadata || {}) as Record<string, unknown>
  const terminal = candidate.status === 'CONFIRMED' || candidate.status === 'REJECTED'
  const history = candidate.growth_history || []
  const governable = candidate.governable !== false && candidate.kind !== 'REINFORCEMENT'
  const placement = placementLabel(candidate, galaxies)

  return (
    <aside className="sai-pu__inspector">
      <header>
        <div>
          <p className="sai-pu__eyebrow">{candidate.kind}</p>
          <h3>{nodeLabel(candidate)}</h3>
        </div>
        <button type="button" onClick={onClose} aria-label="關閉">
          ×
        </button>
      </header>

      {typeof payload.description === 'string' && payload.description && (
        <p className="sai-pu__desc">{payload.description}</p>
      )}

      <dl className="sai-pu__meta">
        <dt>狀態</dt>
        <dd>{candidate.status}</dd>
        {placement && (
          <>
            <dt>星系</dt>
            <dd>{placement}</dd>
          </>
        )}
        {candidate.status === 'CONFIRMED' && typeof metadata.approved_at === 'string' && (
          <>
            <dt>確認於</dt>
            <dd>
              {metadata.approved_at.slice(0, 16).replace('T', ' ')}
              {typeof metadata.approved_by === 'string' && metadata.approved_by
                ? ` · ${metadata.approved_by}`
                : ''}
            </dd>
          </>
        )}
        {candidate.recent_changes && (
          <>
            <dt>最近變化</dt>
            <dd>{candidate.recent_changes}</dd>
          </>
        )}
        <dt>來源</dt>
        <dd>{String(provenance.origin || '—')}</dd>
        {candidate.run_id && (
          <>
            <dt>run</dt>
            <dd className="sai-pu__mono">{candidate.run_id}</dd>
          </>
        )}
        {(candidate.source_refs || []).length > 0 && (
          <>
            <dt>依據</dt>
            <dd className="sai-pu__mono">{(candidate.source_refs || []).join(', ')}</dd>
          </>
        )}
        <dt>建立</dt>
        <dd>{candidate.created_at.slice(0, 16).replace('T', ' ')}</dd>
        {typeof provenance.note === 'string' && provenance.note && (
          <>
            <dt>理由</dt>
            <dd>{provenance.note}</dd>
          </>
        )}
      </dl>

      {history.length > 0 && (
        <GrowthHistoryList items={history} />
      )}

      {!governable ? (
        <p className="sai-pu__muted">
          這是既有知識的變化紀錄，不是獨立知識節點 — 無法確認或拒絕。
        </p>
      ) : terminal ? (
        <p className="sai-pu__muted">
          已由人決定，不能再改。修正請建立新的候選。
        </p>
      ) : (
        <div className="sai-pu__actions">
          <button
            type="button"
            className="is-confirm"
            disabled={busy}
            onClick={() => onDecide(candidate.id, 'confirm')}
          >
            確認
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => onDecide(candidate.id, 'reject')}
          >
            拒絕
          </button>
        </div>
      )}

      <p className="sai-pu__caveat">
        候選 ≠ 事實。Sai 提出了它，但沒有人確認過。
      </p>
    </aside>
  )
}

function GrowthHistoryList({ items }: { items: GrowthHistoryItem[] }) {
  return (
    <div className="sai-pu__history">
      <h4>成長歷程</h4>
      <ul>
        {items.map((item, i) => (
          <li key={item.record_id || `${item.kind}-${i}`}>
            <span className="sai-pu__mark">{item.mark}</span>
            <div>
              <p>
                {item.kind === 'strengthened'
                  ? '強化'
                  : item.kind === 'challenged'
                    ? '挑戰'
                    : item.summary}
                {item.created_at && (
                  <span className="sai-pu__when">
                    {' '}
                    {item.created_at.slice(0, 16).replace('T', ' ')}
                  </span>
                )}
              </p>
              {item.note && <p className="sai-pu__desc">「{item.note}」</p>}
              {item.rationale && !item.note && (
                <p className="sai-pu__desc">{item.rationale}</p>
              )}
              {item.rationale && item.note && (
                <p className="sai-pu__muted">強化理由：{item.rationale}</p>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
