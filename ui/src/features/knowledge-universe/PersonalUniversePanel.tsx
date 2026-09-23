import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { prefersReducedMotion } from './adapter/camera'
import {
  runtimeAttachPlacement,
  runtimeConfirmDomain,
  runtimeConfirmSelfItem,
  runtimeDetachPlacement,
  runtimeRejectDomain,
  runtimeRejectSelfItem,
  runtimeRenameDomain,
  runtimeWorldReset,
  runtimeWorldResetPreview,
  type DomainCandidateView,
  type DomainPlacementView,
  type GrowthHistoryItem,
  type KnowledgeCandidate,
  type PersonalUniverseView,
  type SelfItemView,
  type WorldResetPreview,
  type WorldResetResult,
} from '../../lib/runtimeApi'
import type { PersonalUniverseState } from './usePersonalUniverse'
import { domainStatusLabel, domainWhyText, placementWhyText, selfOriginLabel, selfWhyText, unassignedText } from './worldExplain'
import './personal-universe.css'

/**
 * The Personal Universe, live — and, since WORLD-001D, the Personal World:
 * Self + Domains forming + Knowledge + how they connect, all in one place a
 * person can inspect and correct during ordinary use. No separate
 * "settings-like" admin app (WORLD-001D's own instruction) — this remains
 * the one panel.
 *
 * TWO THINGS THIS DELIBERATELY DOES NOT DO
 * - It does not present Marketing / Psychology / Anthropology as the universe.
 *   They are seed galaxies inside it, and emerging knowledge is allowed to sit
 *   outside all three rather than being forced into one.
 * - It does not make a candidate look like knowledge. Everything grown is
 *   outlined rather than filled, carries its status, and offers only the
 *   actions a person may take — Sai has none of these capabilities itself.
 *
 * LIVING-003-LIVE-001 projection rule (defense in depth — API already filters):
 *   Knowledge object ≠ Growth event ≠ Reinforcement record.
 *   REINFORCEMENT / challenge-change rows never appear as Emerging nodes.
 *
 * LIVING-003-LIVE-002: confirming a candidate is not deletion. It is the
 * SAME object moving from Emerging (outline, provisional) into Confirmed
 * (filled, stable) — two sections below, same node id, never recreated.
 * WORLD-001D's Domain confirm/reject/rename and Placement attach/detach
 * follow the exact same identity discipline (ADR-036/037).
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

type Selection =
  | { kind: 'knowledge'; data: KnowledgeCandidate }
  | { kind: 'self'; data: SelfItemView }
  | { kind: 'domain'; data: DomainCandidateView }

type RecentChange = { at: string; text: string }

/** Bounded, latest-timestamp aggregation across data WORLD-001A/B/C already
 *  produce — never a new event-sourcing system (the ticket's own
 *  instruction: render this from timestamps rather than build one). */
function recentWorldChanges(
  selfItems: SelfItemView[],
  domains: DomainCandidateView[],
  limit = 8,
): RecentChange[] {
  const rows: RecentChange[] = []
  for (const d of domains) {
    const at = (d as unknown as { updated_at?: string }).updated_at
    if (at) rows.push({ at, text: `領域「${d.label}」${domainStatusLabel(d.lifecycle) === '形成中' ? '開始形成' : domainStatusLabel(d.lifecycle)}` })
  }
  for (const s of selfItems) {
    const at = (s as unknown as { updated_at?: string; created_at?: string }).updated_at
      || (s as unknown as { created_at?: string }).created_at
    if (at) rows.push({ at, text: `新的自我項目：${s.title}` })
  }
  return rows.sort((a, b) => (a.at < b.at ? 1 : -1)).slice(0, limit)
}

/**
 * `view`/`graph`/`events`/`error`/`busy`/`confirm`/`reject`/`reload` come
 * from `usePersonalUniverse()`, owned by `KnowledgeUniverseApp` and shared
 * with the 3D canvas's runtime-node merge — this panel does not fetch on its
 * own, so there is exactly one `/v1/universe` + `/v1/world/graph` read per
 * page, not one per consumer. `graph` is null whenever world.enabled is off
 * (the default for real user data) — every new section below degrades to
 * its own calm empty state rather than an error.
 */
export function PersonalUniversePanel({
  view,
  graph,
  events,
  error,
  busy,
  confirm,
  reject,
  reload,
}: PersonalUniverseState) {
  const [selected, setSelected] = useState<Selection | null>(null)
  const [worldBusy, setWorldBusy] = useState(false)
  const [worldError, setWorldError] = useState<string | null>(null)

  // WORLD-001E.1 — danger zone: collapsed by default, never a one-click
  // action. previewing -> confirmText must exactly match RESET -> resetting.
  const [dangerOpen, setDangerOpen] = useState(false)
  const [resetPreview, setResetPreview] = useState<WorldResetPreview | null>(null)
  const [resetPreviewBusy, setResetPreviewBusy] = useState(false)
  const [resetConfirmText, setResetConfirmText] = useState('')
  const [resetBusy, setResetBusy] = useState(false)
  const [resetError, setResetError] = useState<string | null>(null)
  const [resetResult, setResetResult] = useState<WorldResetResult | null>(null)

  const loadResetPreview = async () => {
    setResetPreviewBusy(true)
    setResetError(null)
    try {
      setResetPreview(await runtimeWorldResetPreview())
    } catch (err) {
      setResetError(err instanceof Error ? err.message : '預覽失敗，請稍後再試')
    } finally {
      setResetPreviewBusy(false)
    }
  }

  const runReset = async () => {
    setResetBusy(true)
    setResetError(null)
    try {
      const result = await runtimeWorldReset(resetConfirmText)
      setResetResult(result)
      setResetPreview(null)
      setResetConfirmText('')
      await reload()
    } catch (err) {
      setResetError(err instanceof Error ? err.message : '重置失敗，你的世界尚未變更')
    } finally {
      setResetBusy(false)
    }
  }

  const runWorldAction = async <T,>(fn: () => Promise<T>, onDone?: (result: T) => void) => {
    setWorldBusy(true)
    setWorldError(null)
    try {
      const result = await fn()
      await reload()
      onDone?.(result)
    } catch (err) {
      setWorldError(err instanceof Error ? err.message : '操作失敗，請稍後再試')
    } finally {
      setWorldBusy(false)
    }
  }

  // Rejected + growth-event records are already excluded by the API
  // (LIVING-003-LIVE-002 rule 7); the kind/title checks here are defense in
  // depth against an older runtime, not the primary filter.
  const nodes = useMemo(() => (view?.candidates || []).filter(isUniverseNode), [view])
  const emerging = useMemo(() => nodes.filter((c) => !isConfirmed(c)), [nodes])
  const confirmed = useMemo(() => nodes.filter(isConfirmed), [nodes])

  const decide = async (id: string, action: 'confirm' | 'reject') => {
    // Deciding on an Emerging item moves the card to the next one, so a
    // review goes down the list without scrolling. Captured before the
    // call: the decided item leaves the Emerging list afterwards.
    const i = emerging.findIndex((c) => c.id === id)
    const next = i >= 0 ? (emerging[i + 1] ?? emerging[i - 1] ?? null) : null
    const updated = action === 'confirm' ? await confirm(id) : await reject(id)
    if (!updated) return
    if (i >= 0) setSelected(next ? { kind: 'knowledge', data: next } : null)
    else setSelected({ kind: 'knowledge', data: updated })
  }

  const selfItems = useMemo(() => graph?.self_items ?? [], [graph])
  const domains = useMemo(() => (graph?.domains ?? []).filter((d) => d.lifecycle !== 'REJECTED'), [graph])
  const domainsForming = useMemo(() => domains.filter((d) => d.lifecycle !== 'CONFIRMED'), [domains])
  const domainsConfirmed = useMemo(() => domains.filter((d) => d.lifecycle === 'CONFIRMED'), [domains])
  const recentChanges = useMemo(() => recentWorldChanges(selfItems, domains), [selfItems, domains])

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

  // The review card opens where the person clicked (next to the row), not
  // at the bottom of the panel — a long Emerging list used to push it far
  // below the fold.
  const detail = selected && (
    <InlineDetail key={`${selected.kind}-${selected.data.id}`}>
      {selected?.kind === 'knowledge' && (
        <CandidateInspector
          candidate={selected.data}
          galaxies={view.universe.galaxies}
          graph={graph}
          busy={busy}
          worldBusy={worldBusy}
          onClose={() => setSelected(null)}
          onDecide={decide}
          onAttach={(domainRef) =>
            runWorldAction(() => runtimeAttachPlacement(selected.data.id, domainRef))
          }
          onDetach={(placementId) =>
            runWorldAction(() => runtimeDetachPlacement(placementId))
          }
        />
      )}
      {selected?.kind === 'self' && (
        <SelfInspector
          item={selected.data}
          busy={worldBusy}
          onClose={() => setSelected(null)}
          onConfirm={() => runWorldAction(() => runtimeConfirmSelfItem(selected.data.id), (item) => setSelected({ kind: 'self', data: item }))}
          onReject={() => runWorldAction(() => runtimeRejectSelfItem(selected.data.id), () => setSelected(null))}
        />
      )}
      {selected?.kind === 'domain' && (
        <DomainInspector
          domain={selected.data}
          graph={graph}
          busy={worldBusy}
          onClose={() => setSelected(null)}
          onConfirm={() => runWorldAction(() => runtimeConfirmDomain(selected.data.id), (d) => setSelected({ kind: 'domain', data: d }))}
          onReject={() => runWorldAction(() => runtimeRejectDomain(selected.data.id), () => setSelected(null))}
          onRename={(label) => runWorldAction(() => runtimeRenameDomain(selected.data.id, label), (d) => setSelected({ kind: 'domain', data: d }))}
        />
      )}
    </InlineDetail>
  )
  const selectedConfirmed =
    selected?.kind === 'knowledge' && confirmed.some((c) => c.id === selected.data.id)

  const totals = view.totals
  const anyGrowth = COUNT_LABELS.some(([key]) => (totals[key] ?? 0) > 0)
  const worldCompletelyEmpty =
    graph !== null && selfItems.length === 0 && domains.length === 0 && nodes.length === 0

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
        {graph && (
          <>
            <span className="sai-pu__galaxy is-self">你的世界 · {selfItems.length}</span>
            <span className="sai-pu__galaxy is-emerging">領域形成中 · {domainsForming.length}</span>
            {domainsConfirmed.length > 0 && (
              <span className="sai-pu__galaxy is-confirmed">領域已確認 · {domainsConfirmed.length}</span>
            )}
          </>
        )}
        <span className="sai-pu__galaxy is-emerging">Emerging · {emerging.length}</span>
        <span className="sai-pu__galaxy is-confirmed">Confirmed · {confirmed.length}</span>
      </div>

      {worldCompletelyEmpty && (
        <div className="sai-pu__empty-world">
          <p>
            這個世界會從你平常的對話和啟用的來源中慢慢長出來 — 不需要先設定分類。
          </p>
          <p className="sai-pu__muted">
            隨著你多聊幾次，Sai 會開始注意到你關心的領域、認識關於你的一些事，並把相關的知識連在一起。
            這裡出現的每一項，在你確認之前都只是暫定的。
          </p>
        </div>
      )}

      {worldError && <p className="sai-pu__error">{worldError}</p>}

      {/* --- Self ------------------------------------------------------ */}
      {graph && (
        <div className="sai-pu__section">
          <h3>關於你</h3>
          {selfItems.length === 0 ? (
            <p className="sai-pu__muted">Sai 正在認識你 — 多聊幾次之後，這裡會開始出現你提過的偏好、專案或目標。</p>
          ) : (
            <ul className="sai-pu__list sai-pu__list--chips">
              {selfItems.map((s) => (
                <li key={s.id}>
                  <button
                    type="button"
                    className={`sai-pu__node is-${s.lifecycle === 'CONFIRMED' ? 'confirmed' : 'observed'} ${
                      selected?.kind === 'self' && selected.data.id === s.id ? 'is-open' : ''
                    }`}
                    onClick={() => setSelected({ kind: 'self', data: s })}
                  >
                    <span className="sai-pu__node-dot" aria-hidden />
                    <span className="sai-pu__node-title">
                      <span className="sai-pu__self-category">{s.category}</span> {s.title}
                    </span>
                    <span className="sai-pu__node-status">{selfOriginLabel(s.origin)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {selected?.kind === 'self' && detail}
        </div>
      )}

      {/* --- Domains ----------------------------------------------------- */}
      {graph && (
        <div className="sai-pu__section">
          <h3>正在形成的領域</h3>
          {domains.length === 0 ? (
            <p className="sai-pu__muted">
              領域需要重複或明確的訊號才會出現 — 例如你多次聊到同一個主題，或直接說「這是我關心的領域」。
            </p>
          ) : (
            <ul className="sai-pu__list sai-pu__list--chips">
              {domains.map((d) => (
                <li key={d.id}>
                  <button
                    type="button"
                    className={`sai-pu__node is-${d.lifecycle === 'CONFIRMED' ? 'confirmed' : 'observed'} ${
                      selected?.kind === 'domain' && selected.data.id === d.id ? 'is-open' : ''
                    }`}
                    onClick={() => setSelected({ kind: 'domain', data: d })}
                  >
                    <span className="sai-pu__node-dot" aria-hidden />
                    <span className="sai-pu__node-title">{d.label}</span>
                    <span className="sai-pu__node-status">{domainStatusLabel(d.lifecycle)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {selected?.kind === 'domain' && detail}
        </div>
      )}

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
                      selected?.kind === 'knowledge' && selected.data.id === c.id ? 'is-open' : ''
                    }`}
                    onClick={() => setSelected({ kind: 'knowledge', data: c })}
                  >
                    <span className="sai-pu__node-dot" aria-hidden />
                    <span className="sai-pu__node-title">{nodeLabel(c)}</span>
                    <span className="sai-pu__node-status">{c.status}</span>
                  </button>
                  {selected?.kind === 'knowledge' && selected.data.id === c.id && detail}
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

      {/* --- Recent world changes (WORLD-001D) --------------------------- */}
      {graph && recentChanges.length > 0 && (
        <div className="sai-pu__section">
          <h3>最近的世界變化</h3>
          <ul className="sai-pu__events">
            {recentChanges.map((c, i) => (
              <li key={`${c.at}-${i}`}>
                <span className="sai-pu__when">{c.at.slice(0, 16).replace('T', ' ')}</span>
                {c.text}
              </li>
            ))}
          </ul>
        </div>
      )}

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
                  className={`sai-pu__node is-confirmed ${selected?.kind === 'knowledge' && selected.data.id === c.id ? 'is-open' : ''}`}
                  onClick={() => setSelected({ kind: 'knowledge', data: c })}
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
        {selectedConfirmed && detail}
      </div>

      {/* --- Danger zone (WORLD-001E.1) ---------------------------------
          Deliberately the last thing in the panel, deliberately quiet, and
          deliberately never a one-click action: preview -> typed "RESET"
          -> execute. Only ever touches Self items/Domain Signals/Domain
          Candidates/Placements written by Personal World's own automatic
          extraction — Knowledge, Sources, chat history and settings are
          never read or written by this action. */}
      {graph && (
        <div className="sai-pu__danger-zone">
          <button type="button" className="sai-pu__danger-toggle" onClick={() => setDangerOpen((v) => !v)}>
            {dangerOpen ? '︿ 進階 / 危險區域' : '﹀ 進階 / 危險區域'}
          </button>
          {dangerOpen && (
            <div className="sai-pu__danger-body">
              <h4>重置 Personal World</h4>
              <p>
                如果 Sai 最近記錄的「關於你」或「正在形成的領域」出現太多雜訊或錯誤，你可以在這裡重新開始
                Personal World 的形成過程。
              </p>
              <p className="sai-pu__muted">
                這不會刪除你的 Knowledge、來源或對話紀錄——只會重置 Sai 自動記錄的自我項目與領域資料，
                且會先建立快照，之後仍可還原。
              </p>

              {resetError && <p className="sai-pu__error">{resetError}</p>}

              {resetResult && (
                <p className="sai-pu__muted">
                  已重置。快照 ID：<span className="sai-pu__mono">{resetResult.snapshot_id}</span>
                  ——如需還原，請保留這組 ID。
                </p>
              )}

              {!resetPreview ? (
                <div className="sai-pu__actions">
                  <button type="button" disabled={resetPreviewBusy} onClick={loadResetPreview}>
                    {resetPreviewBusy ? '讀取中…' : '預覽重置範圍'}
                  </button>
                </div>
              ) : (
                <>
                  <dl className="sai-pu__danger-counts">
                    <dt>將被重置</dt>
                    <dd>
                      自我項目 {resetPreview.reset.personal_context_self_items}・
                      領域信號 {resetPreview.reset.domain_signals}・
                      領域候選 {resetPreview.reset.domain_candidates}・
                      知識連結 {resetPreview.reset.domain_placements}
                    </dd>
                    <dt>會保留</dt>
                    <dd>
                      {Object.entries(resetPreview.preserve)
                        .map(([k, v]) => `${k}: ${v}`)
                        .join('、')}
                    </dd>
                  </dl>
                  <p className="sai-pu__caveat">{resetPreview.preserve_note}</p>
                  <p>輸入「RESET」以確認：</p>
                  <input
                    type="text"
                    value={resetConfirmText}
                    onChange={(e) => setResetConfirmText(e.target.value)}
                    placeholder="RESET"
                    aria-label="輸入 RESET 以確認重置"
                  />
                  <div className="sai-pu__actions">
                    <button
                      type="button"
                      className="is-danger"
                      disabled={resetBusy || resetConfirmText !== 'RESET'}
                      onClick={runReset}
                    >
                      {resetBusy ? '重置中…' : '確認重置'}
                    </button>
                    <button
                      type="button"
                      disabled={resetBusy}
                      onClick={() => {
                        setResetPreview(null)
                        setResetConfirmText('')
                      }}
                    >
                      取消
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      )}

    </section>
  )
}

/** Wraps the open card and brings it into view — only as far as needed —
 *  the moment it opens. */
function InlineDetail({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    ref.current?.scrollIntoView({ block: 'nearest', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
  }, [])
  return (
    <div ref={ref} className="sai-pu__inline-detail">
      {children}
    </div>
  )
}

/**
 * What is this, where did it come from, why is it here, and what may I do
 * about it. No editor — the actions are the only ones a person needs and
 * the only ones Sai is not allowed to take.
 */
function CandidateInspector({
  candidate,
  galaxies,
  graph,
  busy,
  worldBusy,
  onClose,
  onDecide,
  onAttach,
  onDetach,
}: {
  candidate: KnowledgeCandidate
  galaxies: PersonalUniverseView['universe']['galaxies']
  graph: PersonalUniverseState['graph']
  busy: boolean
  worldBusy: boolean
  onClose: () => void
  onDecide: (id: string, action: 'confirm' | 'reject') => void
  onAttach: (domainRef: string) => void
  onDetach: (placementId: string) => void
}) {
  const [attachTarget, setAttachTarget] = useState('')
  const provenance = (candidate.provenance || {}) as Record<string, unknown>
  const payload = (candidate.payload || {}) as Record<string, unknown>
  const metadata = (candidate.metadata || {}) as Record<string, unknown>
  const terminal = candidate.status === 'CONFIRMED' || candidate.status === 'REJECTED'
  const history = candidate.growth_history || []
  const governable = candidate.governable !== false && candidate.kind !== 'REINFORCEMENT'
  const placement = placementLabel(candidate, galaxies)

  const graphNode = graph?.knowledge_nodes.find((n) => n.id === candidate.id)
  const activePlacements: DomainPlacementView[] = graphNode?.domain_placements ?? []
  const placedDomainIds = new Set(activePlacements.map((p) => p.domain_ref))
  const attachableDomains = (graph?.domains ?? []).filter(
    (d) => d.lifecycle !== 'REJECTED' && !placedDomainIds.has(d.id),
  )
  const domainLabel = (id: string) => graph?.domains.find((d) => d.id === id)?.label ?? id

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

      {/* WORLD-001D: many-to-many placement — "位於：" list, each with a
          detach action, plus attach-to-another-Domain below. */}
      {graph && (
        <div className="sai-pu__placements">
          <h4>位於</h4>
          {activePlacements.length === 0 ? (
            <p className="sai-pu__muted">{unassignedText()}</p>
          ) : (
            <ul>
              {activePlacements.map((p) => (
                <li key={p.id}>
                  <span className="sai-pu__placement-label">{domainLabel(p.domain_ref)}</span>
                  <span className="sai-pu__desc sai-pu__placement-why">{placementWhyText(p, domainLabel(p.domain_ref))}</span>
                  <button type="button" disabled={worldBusy} onClick={() => onDetach(p.id)}>
                    移除
                  </button>
                </li>
              ))}
            </ul>
          )}
          {attachableDomains.length > 0 && (
            <div className="sai-pu__attach">
              <select value={attachTarget} onChange={(e) => setAttachTarget(e.target.value)} aria-label="加入其他領域">
                <option value="">加入其他領域…</option>
                {attachableDomains.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.label}
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={worldBusy || !attachTarget}
                onClick={() => {
                  if (attachTarget) {
                    onAttach(attachTarget)
                    setAttachTarget('')
                  }
                }}
              >
                加入
              </button>
            </div>
          )}
        </div>
      )}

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
        候選 ≠ 事實。Sai 提出了它，但沒有人確認過。已確認 = 你接受它進入你的工作模型，不代表外部驗證。
      </p>
    </aside>
  )
}

function SelfInspector({
  item,
  busy,
  onClose,
  onConfirm,
  onReject,
}: {
  item: SelfItemView
  busy: boolean
  onClose: () => void
  onConfirm: () => void
  onReject: () => void
}) {
  const terminal = item.lifecycle === 'CONFIRMED' || item.lifecycle === 'REJECTED'
  return (
    <aside className="sai-pu__inspector">
      <header>
        <div>
          <p className="sai-pu__eyebrow">{item.category}</p>
          <h3>{item.title}</h3>
        </div>
        <button type="button" onClick={onClose} aria-label="關閉">
          ×
        </button>
      </header>
      <p className="sai-pu__desc">{item.content}</p>
      <dl className="sai-pu__meta">
        <dt>狀態</dt>
        <dd>{item.lifecycle === 'CONFIRMED' ? '已確認' : item.lifecycle === 'REJECTED' ? '已拒絕' : '待確認'}</dd>
        <dt>來源</dt>
        <dd>{selfOriginLabel(item.origin)}</dd>
        <dt>為什麼 Sai 覺得這是關於我的</dt>
        <dd>{selfWhyText(item)}</dd>
      </dl>
      {item.lifecycle === 'CANDIDATE' && !terminal ? (
        <div className="sai-pu__actions">
          <button type="button" className="is-confirm" disabled={busy} onClick={onConfirm}>
            對，這是我
          </button>
          <button type="button" disabled={busy} onClick={onReject}>
            不是我
          </button>
        </div>
      ) : (
        <p className="sai-pu__muted">
          {item.origin === 'DECLARED' ? '你自己說的，仍可標記為不正確。' : '已由人決定。'}
        </p>
      )}
      {item.origin === 'DECLARED' && item.lifecycle !== 'REJECTED' && (
        <div className="sai-pu__actions">
          <button type="button" disabled={busy} onClick={onReject}>
            這不正確
          </button>
        </div>
      )}
      <p className="sai-pu__caveat">你說過的 ≠ Sai 推測的。確認 = 你接受它，不是外部驗證。</p>
    </aside>
  )
}

function DomainInspector({
  domain,
  graph,
  busy,
  onClose,
  onConfirm,
  onReject,
  onRename,
}: {
  domain: DomainCandidateView
  graph: PersonalUniverseState['graph']
  busy: boolean
  onClose: () => void
  onConfirm: () => void
  onReject: () => void
  onRename: (label: string) => void
}) {
  const [renaming, setRenaming] = useState(false)
  const [renameValue, setRenameValue] = useState(domain.label)
  const relatedCount = graph?.placements.filter((p) => p.domain_ref === domain.id).length ?? 0
  const supportTypes = Object.keys(domain.origin_mix)

  return (
    <aside className="sai-pu__inspector">
      <header>
        <div>
          <p className="sai-pu__eyebrow">{domainStatusLabel(domain.lifecycle)}</p>
          {renaming ? (
            <input
              className="sai-pu__rename-input"
              value={renameValue}
              onChange={(e) => setRenameValue(e.target.value)}
              aria-label="領域名稱"
            />
          ) : (
            <h3>{domain.label}</h3>
          )}
        </div>
        <button type="button" onClick={onClose} aria-label="關閉">
          ×
        </button>
      </header>

      <dl className="sai-pu__meta">
        <dt>為什麼會出現</dt>
        <dd>{domainWhyText(domain)}</dd>
        <dt>觀察次數</dt>
        <dd>{domain.observation_count}</dd>
        {supportTypes.length > 0 && (
          <>
            <dt>支持類型</dt>
            <dd>{supportTypes.join('、')}</dd>
          </>
        )}
        <dt>相關知識</dt>
        <dd>{relatedCount} 項</dd>
      </dl>

      {domain.lifecycle !== 'REJECTED' && (
        <div className="sai-pu__actions">
          {domain.lifecycle !== 'CONFIRMED' && (
            <button type="button" className="is-confirm" disabled={busy} onClick={onConfirm}>
              確認這個領域
            </button>
          )}
          <button type="button" disabled={busy} onClick={onReject}>
            拒絕
          </button>
          {renaming ? (
            <>
              <button
                type="button"
                disabled={busy || !renameValue.trim()}
                onClick={() => {
                  onRename(renameValue.trim())
                  setRenaming(false)
                }}
              >
                儲存名稱
              </button>
              <button type="button" disabled={busy} onClick={() => { setRenaming(false); setRenameValue(domain.label) }}>
                取消
              </button>
            </>
          ) : (
            <button type="button" disabled={busy} onClick={() => setRenaming(true)}>
              重新命名
            </button>
          )}
        </div>
      )}

      <p className="sai-pu__caveat">
        這個領域正在你的世界裡形成，不是客觀分類、也不是靜態星系。確認只代表你接受它，不代表外部驗證。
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
