import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  runtimeConfirmCandidate,
  runtimeGrowth,
  runtimeRejectCandidate,
  runtimeUniverse,
  type GrowthEvent,
  type GrowthHistoryItem,
  type KnowledgeCandidate,
  type PersonalUniverseView,
} from '../../lib/runtimeApi'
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
 */

const COUNT_LABELS: [keyof PersonalUniverseView['totals'], string, string][] = [
  ['concepts_added', '+', 'concepts'],
  ['relations_added', '+', 'relations'],
  ['evidence_added', '+', 'evidence'],
  ['concepts_strengthened', '↑', 'strengthened'],
  ['concepts_challenged', '↘', 'challenged'],
]

/** Growth-event records must never render as Knowledge nodes. */
function isEmergingKnowledgeNode(c: KnowledgeCandidate): boolean {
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

function nodeLabel(c: KnowledgeCandidate): string {
  return c.display_title || c.title
}

export function PersonalUniversePanel() {
  const [view, setView] = useState<PersonalUniverseView | null>(null)
  const [events, setEvents] = useState<GrowthEvent[]>([])
  const [selected, setSelected] = useState<KnowledgeCandidate | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setError(null)
    try {
      const [universe, growth] = await Promise.all([runtimeUniverse(), runtimeGrowth(12)])
      setView(universe)
      setEvents(growth.events)
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : '無法連線 runtime — 啟動後才看得到即時成長',
      )
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const decide = useCallback(
    async (id: string, action: 'confirm' | 'reject') => {
      setBusy(true)
      try {
        const updated =
          action === 'confirm'
            ? await runtimeConfirmCandidate(id)
            : await runtimeRejectCandidate(id)
        setSelected(updated)
        await load()
      } catch (err) {
        setError(err instanceof Error ? err.message : '操作失敗')
      } finally {
        setBusy(false)
      }
    },
    [load],
  )

  // Rejected + growth-event records stay out of Emerging.
  const emerging = useMemo(
    () => (view?.candidates || []).filter(isEmergingKnowledgeNode),
    [view],
  )
  const rejectedCount = useMemo(() => {
    const all = view?.candidates || []
    return all.filter((c) => c.status === 'REJECTED' && c.kind !== 'REINFORCEMENT').length
  }, [view])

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
      </div>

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
          {rejectedCount > 0 && (
            <p className="sai-pu__muted">{rejectedCount} 個已拒絕（不再顯示）</p>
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

      {selected && (
        <CandidateInspector
          candidate={selected}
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
  busy,
  onClose,
  onDecide,
}: {
  candidate: KnowledgeCandidate
  busy: boolean
  onClose: () => void
  onDecide: (id: string, action: 'confirm' | 'reject') => void
}) {
  const provenance = (candidate.provenance || {}) as Record<string, unknown>
  const payload = (candidate.payload || {}) as Record<string, unknown>
  const terminal = candidate.status === 'CONFIRMED' || candidate.status === 'REJECTED'
  const history = candidate.growth_history || []
  const governable = candidate.governable !== false && candidate.kind !== 'REINFORCEMENT'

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
