import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { prefersReducedMotion } from './adapter/camera'
import {
  runtimeAttachPlacement,
  runtimeCandidate,
  runtimeConfirmDomain,
  runtimeConfirmSelfItem,
  runtimeDetachPlacement,
  runtimeRejectDomain,
  runtimeRejectSelfItem,
  runtimeRenameDomain,
  runtimeWorldReset,
  runtimeWorldResetPreview,
  RuntimeHttpError,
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
import { candidateLabel, candidateNames, groupReviewCandidates, type ReviewGroup } from './candidateReview'
import './personal-universe.css'

/**
 * The Personal Universe, live — and, since WORLD-001D, the Personal World:
 * Self + Domains forming + Knowledge + how they connect, all in one place a
 * person can inspect and correct during ordinary use. No separate
 * "settings-like" admin app (WORLD-001D's own instruction) — this remains
 * the one panel.
 *
 * TWO THINGS THIS DELIBERATELY DOES NOT DO
 * - It does not invent galaxies. Since ADR-058 no galaxy ships with Sai; the
 *   list shows only governed ones, and emerging knowledge may sit outside any
 *   galaxy rather than being forced into one.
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

function placementLabel(c: KnowledgeCandidate, galaxies: PersonalUniverseView['universe']['galaxies'], english = false): string | null {
  const placement = c.placement
  if (!placement) return null
  if (placement.method === 'assigned' && placement.galaxy_id) {
    return galaxies.find((g) => g.id === placement.galaxy_id)?.label ?? placement.galaxy_id
  }
  return english ? 'Unassigned' : '尚未分類'
}

function selfCategoryLabel(category: string): string {
  return ({ PROJECT: '專案', VALUE: '重視', GOAL: '目標', PREFERENCE: '偏好', INTEREST: '興趣', CONSTRAINT: '限制', LANGUAGE: '語言' } as Record<string, string>)[category] || category
}

type Selection =
  | { kind: 'knowledge'; data: KnowledgeCandidate }
  | { kind: 'self'; data: SelfItemView }
  | { kind: 'domain'; data: DomainCandidateView }

type RecentChange = { at: string; text: string }

function previewReviewGroups(groups: ReviewGroup[], selectedId: string | null, expanded: boolean): ReviewGroup[] {
  if (expanded || groups.length <= 5) return groups
  const preview = groups.slice(0, 5)
  const selectedGroup = groups.find((group) => group.candidates.some((candidate) => candidate.id === selectedId))
  return selectedGroup && !preview.includes(selectedGroup) ? [...preview, selectedGroup] : preview
}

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
  revise,
  reload,
  focusCandidateId,
  onDismissFocus,
  onFocusedCandidateReady,
}: PersonalUniverseState & {
  focusCandidateId?: string | null
  onDismissFocus?: () => void
  onFocusedCandidateReady?: (candidateId: string, closeButton: HTMLButtonElement) => void
}) {
  const { t, i18n } = useTranslation('knowledge')
  const english = i18n.language.startsWith('en')
  const [selected, setSelected] = useState<Selection | null>(null)
  const lastFocusId = useRef<string | null>(null)
  const [reviewExpanded, setReviewExpanded] = useState(false)
  const [contextExpanded, setContextExpanded] = useState(false)
  const [selfExpanded, setSelfExpanded] = useState(false)
  const [contextOpen, setContextOpen] = useState(false)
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
  const names = useMemo(() => candidateNames(nodes), [nodes])
  const reviewGroups = useMemo(() => groupReviewCandidates(emerging, english, names), [emerging, english, names])
  const readyGroups = useMemo(() => reviewGroups.filter((group) => !group.needsContext), [reviewGroups])
  const contextGroups = useMemo(() => reviewGroups.filter((group) => group.needsContext), [reviewGroups])

  useEffect(() => {
    if (!focusCandidateId) {
      lastFocusId.current = null
      return
    }
    if (lastFocusId.current === focusCandidateId) return
    const candidate = nodes.find((item) => item.id === focusCandidateId)
    if (candidate) {
      lastFocusId.current = focusCandidateId
      setSelected({ kind: 'knowledge', data: candidate })
      if (contextGroups.some((group) => group.candidates.some((item) => item.id === candidate.id))) setContextOpen(true)
    }
  }, [focusCandidateId, nodes, contextGroups])

  const decide = async (id: string, action: 'confirm' | 'reject', revision?: number) => {
    // Deciding on an Emerging item moves the card to the next one, so a
    // review goes down the list without scrolling. Captured before the
    // call: the decided item leaves the Emerging list afterwards.
    const i = emerging.findIndex((c) => c.id === id)
    const next = i >= 0 ? (emerging[i + 1] ?? emerging[i - 1] ?? null) : null
    const updated = action === 'confirm' ? await confirm(id, revision) : await reject(id)
    if (!updated) {
      // KNOWLEDGE-GOV-001: the candidate changed since it was shown; show the
      // current version instead of confirming something unseen.
      const fresh = action === 'confirm' ? await runtimeCandidate(id).catch(() => null) : null
      if (fresh) setSelected({ kind: 'knowledge', data: fresh })
      return false
    }
    if (i >= 0) setSelected(next ? { kind: 'knowledge', data: next } : null)
    else setSelected({ kind: 'knowledge', data: updated })
    return true
  }

  const reviseCandidate = async (id: string, fields: Record<string, string>, revision: number) => {
    const updated = await revise(id, fields, revision)
    setSelected({ kind: 'knowledge', data: updated })
    return updated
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
          label={candidateLabel(selected.data, names, english)}
          english={english}
          galaxies={view.universe.galaxies}
          graph={graph}
          busy={busy}
          worldBusy={worldBusy}
          onReady={onFocusedCandidateReady}
          onClose={() => {
            setSelected(null)
            if (focusCandidateId === selected.data.id) onDismissFocus?.()
          }}
          onDecide={decide}
          onRevise={reviseCandidate}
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
            {t('worldReview.growthOff')}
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
            <span className="sai-pu__galaxy is-self">{t('worldReview.yourWorld')} · {selfItems.length}</span>
            <span className="sai-pu__galaxy is-emerging">{t('worldReview.domainsForming')} · {domainsForming.length}</span>
            {domainsConfirmed.length > 0 && (
              <span className="sai-pu__galaxy is-confirmed">{t('worldReview.domainsConfirmed')} · {domainsConfirmed.length}</span>
            )}
          </>
        )}
        <span className="sai-pu__galaxy is-emerging">{english ? 'To review' : '待你確認'} · {emerging.length}</span>
        <span className="sai-pu__galaxy is-confirmed">{english ? 'Confirmed' : '已確認'} · {confirmed.length}</span>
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
              {(selfExpanded ? selfItems : selfItems.slice(0, 5)).map((s) => (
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
                      <span className="sai-pu__self-category">{english ? s.category : selfCategoryLabel(s.category)}</span> {s.title}
                    </span>
                    <span className="sai-pu__node-status">{selfOriginLabel(s.origin)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {selfItems.length > 5 && (
            <button type="button" className="sai-pu__review-more" onClick={() => setSelfExpanded((value) => !value)}>
              {selfExpanded ? (english ? 'Show fewer' : '收起') : (english ? `Show all ${selfItems.length} items about you` : `查看全部 ${selfItems.length} 筆關於你的項目`)}
            </button>
          )}
          {selected?.kind === 'self' && detail}
        </div>
      )}

      {/* --- Domains ----------------------------------------------------- */}
      {graph && (
        <div className="sai-pu__section">
          <h3>{t('worldReview.domainsHeading')}</h3>
          {domains.length === 0 ? (
            <p className="sai-pu__muted">
              {t('worldReview.domainsEmpty')}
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
                    <span className="sai-pu__node-status">{english ? t(d.lifecycle === 'CONFIRMED' ? 'worldReview.statusConfirmed' : d.lifecycle === 'REJECTED' ? 'worldReview.statusRejected' : 'worldReview.statusForming') : domainStatusLabel(d.lifecycle)}</span>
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
          <h3>{english ? 'Clearer proposals' : '脈絡較清楚的提案'}</h3>
          <p className="sai-pu__muted sai-pu__review-hint">
            {english ? 'These are proposals, not tasks or facts. Open one to see its basis; leave it untouched if unsure.' : '這些是提案，不是待辦，也不是事實。不確定時可以先不處理。'}
          </p>
          {emerging.length === 0 ? (
            <p className="sai-pu__muted">
              還沒有長出東西。對話或啟用一個來源之後才會出現。
            </p>
          ) : (
            <>
              {readyGroups.length === 0 && <p className="sai-pu__muted">{english ? 'No proposals with clear enough context yet.' : '目前沒有脈絡足夠清楚的提案。'}</p>}
              <ReviewList groups={previewReviewGroups(readyGroups, selected?.kind === 'knowledge' ? selected.data.id : null, reviewExpanded)} names={names} selected={selected} onSelect={setSelected} detail={detail} english={english} />
              {readyGroups.length > 5 && (
                <button type="button" className="sai-pu__review-more" onClick={() => setReviewExpanded((value) => !value)}>
                  {reviewExpanded ? (english ? 'Show fewer' : '收起') : (english ? `Show all ${readyGroups.length} proposals` : `查看全部 ${readyGroups.length} 組提案`)}
                </button>
              )}
              {contextGroups.length > 0 && (
                <details className="sai-pu__review-context" open={contextOpen} onToggle={(event) => setContextOpen(event.currentTarget.open)}>
                  <summary>{english ? `Need more context (${contextGroups.length})` : `資訊不足，先不急著確認（${contextGroups.length} 組）`}</summary>
                  <p className="sai-pu__muted">{english ? 'These may be Sai inferences or relationships without readable names. Grouping does not approve or merge anything.' : '這裡可能是 Sai 的推論，或尚無可讀名稱的關聯。分組不會自動確認或合併任何紀錄。'}</p>
                  <ReviewList groups={previewReviewGroups(contextGroups, selected?.kind === 'knowledge' ? selected.data.id : null, contextExpanded)} names={names} selected={selected} onSelect={setSelected} detail={detail} english={english} />
                  {contextGroups.length > 5 && (
                    <button type="button" className="sai-pu__review-more" onClick={() => setContextExpanded((value) => !value)}>
                      {contextExpanded ? (english ? 'Show fewer' : '收起') : (english ? `Show all ${contextGroups.length} groups` : `查看全部 ${contextGroups.length} 組`)}
                    </button>
                  )}
                </details>
              )}
            </>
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
          <h3>{english ? 'Confirmed knowledge' : '已確認的知識'}</h3>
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
                  <span className="sai-pu__node-title">{candidateLabel(c, names, english)}</span>
                  <span className="sai-pu__node-status">
                    {placementLabel(c, view.universe.galaxies, english)}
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

function ReviewList({ groups, names, selected, onSelect, detail, english }: {
  groups: ReviewGroup[]
  names: Map<string, string>
  selected: Selection | null
  onSelect: (selection: Selection) => void
  detail: ReactNode
  english: boolean
}) {
  return (
    <ul className="sai-pu__list">
      {groups.map((group) => (
        <li key={group.key}>
          <ReviewRow candidate={group.candidates[0]} label={group.label} selected={selected} onSelect={onSelect} detail={detail} english={english} />
          {group.candidates.length > 1 && (
            <details className="sai-pu__duplicates" key={selected?.kind === 'knowledge' ? selected.data.id : 'closed'} open={selected?.kind === 'knowledge' && group.candidates.slice(1).some((candidate) => candidate.id === selected.data.id)}>
              <summary>{english ? `${group.candidates.length - 1} similar proposals` : `另有 ${group.candidates.length - 1} 筆相似提案`}</summary>
              <ul className="sai-pu__list">
                {group.candidates.slice(1).map((candidate) => (
                  <li key={candidate.id}>
                    <ReviewRow candidate={candidate} label={candidateLabel(candidate, names, english)} selected={selected} onSelect={onSelect} detail={detail} english={english} />
                  </li>
                ))}
              </ul>
            </details>
          )}
        </li>
      ))}
    </ul>
  )
}

function ReviewRow({ candidate, label, selected, onSelect, detail, english }: {
  candidate: KnowledgeCandidate
  label: string
  selected: Selection | null
  onSelect: (selection: Selection) => void
  detail: ReactNode
  english: boolean
}) {
  const open = selected?.kind === 'knowledge' && selected.data.id === candidate.id
  return (
    <>
      <button
        type="button"
        className={`sai-pu__node is-${candidate.status.toLowerCase()} ${open ? 'is-open' : ''}`}
        onClick={() => onSelect({ kind: 'knowledge', data: candidate })}
        aria-expanded={open}
      >
        <span className="sai-pu__node-dot" aria-hidden />
        <span className="sai-pu__node-title">{label}</span>
        <span className="sai-pu__node-status">{english ? 'Proposal' : '提案'}</span>
      </button>
      {open && detail}
    </>
  )
}

/**
 * What is this, where did it come from, why is it here, and what may I do
 * about it. No editor — the actions are the only ones a person needs and
 * the only ones Sai is not allowed to take.
 */
type RevisionEntry = {
  revision: number
  before?: Record<string, unknown>
  after?: Record<string, unknown>
  grounding?: string
}

/** LIVING-004D / OQ-028: where a research claim came from, as it stood when proposed. */
function ClaimLineage({ payload, english }: { payload: Record<string, unknown>; english: boolean }) {
  const n = (k: string) => (Array.isArray(payload[k]) ? (payload[k] as unknown[]).length : 0)
  const original = typeof payload.original_claim === 'string' ? payload.original_claim : ''
  return (
    <ul className="sai-pu__muted">
      {original && original !== payload.statement && (
        <li>{english ? `Original research claim: ${original}` : `原始研究主張：${original}`}</li>
      )}
      {payload.evidence_scope === 'ORIGINAL_CLAIM_ONLY' ? (
        // materially reworded: the old evidence is the original claim's history, not support for these words
        <li>
          {english
            ? `History of the original claim only: ${n('supporting')} supporting · ${n('challenging')} challenging — not support for this wording`
            : `只是原始主張的歷史脈絡：支持 ${n('supporting')} 則 · 質疑 ${n('challenging')} 則，不是你這個說法的支持`}
        </li>
      ) : (
        <li>
          {english
            ? `When proposed: ${n('supporting')} supporting · ${n('challenging')} challenging (the model's reading of the sources)`
            : `提議當時：支持 ${n('supporting')} 則 · 質疑 ${n('challenging')} 則（模型對來源的判讀）`}
        </li>
      )}
      <li>{english ? 'Confirming means you adopt this claim — Sai did not verify it is true.' : '確認代表你採納這個主張，不代表 Sai 已查證它是真的。'}</li>
    </ul>
  )
}

/** Kinds this UI knows how to govern. A kind from a newer runtime is shown read-only. */
const SUPPORTED_KINDS = new Set(['CONCEPT', 'RELATION', 'EVIDENCE', 'GALAXY_PROMOTION', 'CLAIM'])

/** KNOWLEDGE-GOV-001: mirrors sai.cognition.candidates.EDITABLE_FIELDS. */
const EDITABLE: Record<string, { key: string; zh: string; en: string; max: number; multiline: boolean }[]> = {
  CONCEPT: [
    { key: 'canonical_name', zh: '名稱', en: 'Name', max: 120, multiline: false },
    { key: 'description', zh: '說明', en: 'Description', max: 2000, multiline: true },
  ],
  RELATION: [{ key: 'notes', zh: '說明', en: 'Notes', max: 1000, multiline: true }],
  EVIDENCE: [{ key: 'summary', zh: '內容', en: 'Summary', max: 2000, multiline: true }],
  CLAIM: [{ key: 'statement', zh: '主張', en: 'Claim', max: 300, multiline: true }],
}

function CandidateInspector({
  candidate,
  label,
  english,
  galaxies,
  graph,
  busy,
  worldBusy,
  onClose,
  onDecide,
  onRevise,
  onAttach,
  onDetach,
  onReady,
}: {
  candidate: KnowledgeCandidate
  label: string
  english: boolean
  galaxies: PersonalUniverseView['universe']['galaxies']
  graph: PersonalUniverseState['graph']
  busy: boolean
  worldBusy: boolean
  onClose: () => void
  onDecide: (id: string, action: 'confirm' | 'reject', revision?: number) => Promise<boolean>
  onRevise: (id: string, fields: Record<string, string>, revision: number) => Promise<KnowledgeCandidate>
  onAttach: (domainRef: string) => void
  onDetach: (placementId: string) => void
  onReady?: (candidateId: string, closeButton: HTMLButtonElement) => void
}) {
  const [attachTarget, setAttachTarget] = useState('')
  const { t } = useTranslation('knowledge')
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (closeButtonRef.current) onReady?.(candidate.id, closeButtonRef.current)
  }, [candidate.id, onReady])
  const [draft, setDraft] = useState<Record<string, string> | null>(null)
  const [editNote, setEditNote] = useState<string | null>(null)
  const provenance = (candidate.provenance || {}) as Record<string, unknown>
  const payload = (candidate.payload || {}) as Record<string, unknown>
  const metadata = (candidate.metadata || {}) as Record<string, unknown>
  const origin = String(provenance.origin || '')
  const originLabel = ({
    USER_STATEMENT: english ? 'You said this' : '你直接說過',
    PERSONAL_OBSERVATION: english ? 'Your observation' : '你的觀察',
    SOURCE_GROUNDED: english ? 'From a source' : '來自來源內容',
    SOURCE: english ? 'From a source' : '來自來源內容',
    ASSISTANT_INFERENCE: english ? 'Sai inference' : 'Sai 的推論',
    INFERENCE: english ? 'Sai inference' : 'Sai 的推論',
  } as Record<string, string>)[origin] || (english ? 'Origin unclear' : '來源類型不明')
  // LIVING-004R / I4: a source-grounded item whose quote was never checked.
  const shownOrigin = candidate.grounding === 'UNVERIFIED' ? (english ? 'Source not yet verified' : '來源尚未核驗') : originLabel
  const youtubeRefs = (candidate.source_refs || []).filter((ref) => /^youtube:[A-Za-z0-9_-]{11}$/.test(ref))
  const terminal = candidate.status === 'CONFIRMED' || candidate.status === 'REJECTED'
  const history = candidate.growth_history || []
  const supported = SUPPORTED_KINDS.has(candidate.kind)
  const governable = supported && candidate.governable !== false && candidate.kind !== 'REINFORCEMENT'
  const placement = placementLabel(candidate, galaxies, english)
  // KNOWLEDGE-GOV-001 Edit Before Confirm: user-facing text only (the runtime
  // enforces the same list); identity and endpoints are not editable.
  const editable = EDITABLE[candidate.kind] ?? []
  const revision = typeof metadata.revision === 'number' ? metadata.revision : 0
  const revisions = Array.isArray(metadata.revisions) ? (metadata.revisions as RevisionEntry[]) : []
  const revisedFrom = (provenance.revised_from || null) as Record<string, unknown> | null
  const draftChanged = draft !== null && editable.some((f) => (draft[f.key] ?? '') !== String(payload[f.key] ?? ''))
  const saveEdit = async () => {
    if (!draft) return
    const fields = Object.fromEntries(editable.filter((f) => (draft[f.key] ?? '') !== String(payload[f.key] ?? '')).map((f) => [f.key, draft[f.key] ?? '']))
    try {
      await onRevise(candidate.id, fields, revision)
      setDraft(null)
      setEditNote(english ? 'Saved. It is still a proposal until you confirm it.' : '已儲存。確認之前，它仍然只是提案。')
    } catch (err) {
      const conflict = err instanceof RuntimeHttpError && err.status === 409
      setEditNote(conflict
        ? (english ? 'This proposal changed in the meantime. Close and reopen it to see the latest wording.' : '這個提案剛被修改過，請關閉後重新開啟，看最新的內容。')
        : (english ? 'The edit was not saved. Check the length and try again.' : '沒有儲存成功；請確認內容長度後再試一次。'))
    }
  }
  const confirmShown = async () => {
    const ok = await onDecide(candidate.id, 'confirm', revision)
    if (!ok) setEditNote(english ? 'This proposal changed since you opened it; the latest version is shown. Review it before confirming.' : '這個提案在你開啟後被修改過，已顯示最新版本；請看過再確認。')
  }

  const graphNode = graph?.knowledge_nodes.find((n) => n.id === candidate.id)
  const activePlacements: DomainPlacementView[] = graphNode?.domain_placements ?? []
  const placedDomainIds = new Set(activePlacements.map((p) => p.domain_ref))
  const attachableDomains = (graph?.domains ?? []).filter(
    (d) => d.lifecycle !== 'REJECTED' && !placedDomainIds.has(d.id),
  )
  const domainLabel = (id: string) => graph?.domains.find((d) => d.id === id)?.label ?? id

  return (
    <aside className="sai-pu__inspector" data-testid="candidate-review-inspector" data-candidate-id={candidate.id}>
      <header>
        <div>
          <p className="sai-pu__eyebrow">{candidate.kind === 'RELATION' ? (english ? 'Relationship' : '關聯') : candidate.kind === 'CONCEPT' ? (english ? 'Concept' : '概念') : candidate.kind === 'CLAIM' ? (english ? 'Research claim' : '研究主張') : (english ? 'Knowledge proposal' : '知識提案')}</p>
          <h3>{label}</h3>
        </div>
        <button ref={closeButtonRef} type="button" onClick={onClose} aria-label={t('worldReview.close')}>
          ×
        </button>
      </header>

      {candidate.kind === 'CLAIM' && <ClaimLineage payload={payload} english={english} />}

      {typeof payload.description === 'string' && payload.description && (
        <p className="sai-pu__desc">{payload.description}</p>
      )}
      {typeof payload.notes === 'string' && payload.notes && (
        <p className="sai-pu__desc">{payload.notes}</p>
      )}

      {!terminal && (
        <p className="sai-pu__review-guidance">
          {english ? 'Confirm only if the meaning and basis are clear to you. Otherwise, leave it for later or reject an incorrect proposal.' : '只有在意思與依據都清楚時才確認；看不懂可以先保留，確定有誤再拒絕。'}
        </p>
      )}

      <dl className="sai-pu__meta">
        <dt>{t('worldReview.status')}</dt>
        <dd>
          {candidate.status === 'CONFIRMED'
            ? (english ? 'Confirmed' : '已確認')
            : candidate.status === 'REJECTED'
              ? (english ? 'Rejected' : '已拒絕')
              : (english ? 'Proposed' : '待確認')}
        </dd>
        {placement && (
          <>
            <dt>{t('worldReview.galaxy')}</dt>
            <dd>{placement}</dd>
          </>
        )}
        {candidate.status === 'CONFIRMED' && typeof metadata.approved_at === 'string' && (
          <>
            <dt>{t('worldReview.confirmedAt')}</dt>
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
            <dt>{t('worldReview.recentChanges')}</dt>
            <dd>{candidate.recent_changes}</dd>
          </>
        )}
        <dt>{english ? 'Origin' : '來自'}</dt>
        <dd>{shownOrigin}</dd>
        <dt>{english ? 'Source records' : '來源紀錄'}</dt>
        <dd>{(candidate.source_refs || []).length > 0 ? (english ? `${candidate.source_refs?.length} linked` : `連結 ${candidate.source_refs?.length} 筆`) : (english ? 'No linked source' : '尚無連結來源')}</dd>
        <dt>{t('worldReview.createdAt')}</dt>
        <dd>{candidate.created_at.slice(0, 16).replace('T', ' ')}</dd>
        {typeof provenance.note === 'string' && provenance.note && (
          <>
            <dt>{t('worldReview.reason')}</dt>
            <dd>{provenance.note}</dd>
          </>
        )}
        {typeof provenance.support === 'string' && provenance.support && (
          <><dt>{english ? 'Supporting passage' : '原文依據'}</dt><dd>{provenance.support}</dd></>
        )}
      </dl>

      {youtubeRefs.length > 0 && (
        <p className="sai-pu__source-links">
          {youtubeRefs.map((ref, index) => (
            <a key={ref} href={`https://www.youtube.com/watch?v=${ref.slice(8)}`} target="_blank" rel="noopener noreferrer">
              {english ? `Open source video ${index + 1}` : `查看來源影片 ${index + 1}`} ↗
            </a>
          ))}
        </p>
      )}
      {(candidate.source_refs || []).length > 0 && typeof provenance.support !== 'string' && (
        <p className="sai-pu__muted">{english ? 'A linked source is not proof by itself; check the source before confirming.' : '有來源連結不代表內容已獲證實；確認前仍請核對原文。'}</p>
      )}

      <details className="sai-pu__technical">
        <summary>{english ? 'Technical details' : '技術詳細資訊'}</summary>
        <dl className="sai-pu__meta">
          <dt>ID</dt><dd className="sai-pu__mono">{candidate.id}</dd>
          <dt>{english ? 'Type' : '類型'}</dt><dd className="sai-pu__mono">{candidate.kind}</dd>
          <dt>{english ? 'Origin code' : '來源代碼'}</dt><dd className="sai-pu__mono">{origin || '—'}</dd>
          {candidate.kind === 'RELATION' && <><dt>{english ? 'Endpoints' : '關聯端點'}</dt><dd className="sai-pu__mono">{String(payload.source_ref || '')} → {String(payload.target_ref || '')}</dd></>}
          {candidate.run_id && <><dt>run</dt><dd className="sai-pu__mono">{candidate.run_id}</dd></>}
          {(candidate.source_refs || []).length > 0 && <><dt>{english ? 'Source IDs' : '來源 ID'}</dt><dd className="sai-pu__mono">{candidate.source_refs?.join(', ')}</dd></>}
        </dl>
      </details>

      {/* WORLD-001D: many-to-many placement — "位於：" list, each with a
          detach action, plus attach-to-another-Domain below. */}
      {graph && (
        <div className="sai-pu__placements">
          <h4>{t('worldReview.placedIn')}</h4>
          {activePlacements.length === 0 ? (
            <p className="sai-pu__muted">{english ? t('worldReview.unassigned') : unassignedText()}</p>
          ) : (
            <ul>
              {activePlacements.map((p) => (
                <li key={p.id}>
                  <span className="sai-pu__placement-label">{domainLabel(p.domain_ref)}</span>
                  <span className="sai-pu__desc sai-pu__placement-why">{english ? t(p.explicit ? 'worldReview.placementExplicit' : p.origin_mix.SOURCE_GROUNDED_SIGNAL ? 'worldReview.placementSource' : 'worldReview.placementTurn', { domain: domainLabel(p.domain_ref) }) : placementWhyText(p, domainLabel(p.domain_ref))}</span>
                  <button type="button" disabled={worldBusy} onClick={() => onDetach(p.id)}>
                    {t('worldReview.detach')}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {attachableDomains.length > 0 && (
            <div className="sai-pu__attach">
              <select value={attachTarget} onChange={(e) => setAttachTarget(e.target.value)} aria-label={t('worldReview.attachAria')}>
                <option value="">{t('worldReview.attachPlaceholder')}</option>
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
                {t('worldReview.attach')}
              </button>
            </div>
          )}
        </div>
      )}

      {history.length > 0 && (
        <GrowthHistoryList items={history} />
      )}

      {revisions.length > 0 && (
        <details className="sai-pu__technical">
          <summary>{english ? `Edited by you (${revisions.length})` : `你修改過的文字（${revisions.length} 次）`}</summary>
          <ol className="sai-pu__revisions">
            {revisions.map((r) => (
              <li key={r.revision}>
                {Object.keys(r.after || {}).map((k) => (
                  <p key={k} className="sai-pu__desc">
                    <span className="sai-pu__mono">{k}</span>：「{String(r.before?.[k] ?? '')}」→「{String(r.after?.[k] ?? '')}」
                  </p>
                ))}
                {r.grounding === 'SUPERSEDED' && (
                  <p className="sai-pu__muted">{english ? 'Now your own wording; the original source is kept for reference but no longer counted as support.' : '已改為你的說法；原來源仍保留供參考，但不再算是這段文字的原文依據。'}</p>
                )}
              </li>
            ))}
          </ol>
          {revisedFrom && typeof revisedFrom.support === 'string' && (
            <p className="sai-pu__muted">{english ? 'Original supporting passage' : '原本的原文依據'}：{revisedFrom.support}</p>
          )}
        </details>
      )}

      {draft !== null && (
        <div className="sai-pu__edit" role="group" aria-label={english ? 'Edit before confirming' : '編輯後確認'}>
          {editable.map((f) => (
            <label key={f.key}>
              <span>{english ? f.en : f.zh}</span>
              {f.multiline ? (
                <textarea
                  aria-label={english ? f.en : f.zh}
                  value={draft[f.key] ?? ''}
                  maxLength={f.max}
                  rows={3}
                  onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
                />
              ) : (
                <input
                  aria-label={english ? f.en : f.zh}
                  value={draft[f.key] ?? ''}
                  maxLength={f.max}
                  onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
                />
              )}
            </label>
          ))}
          {draftChanged && (
            <div className="sai-pu__preview" aria-live="polite">
              <p className="sai-pu__eyebrow">{english ? 'Preview of your revision' : '預覽你的修改'}</p>
              {editable.filter((f) => (draft[f.key] ?? '') !== String(payload[f.key] ?? '')).map((f) => (
                <p key={f.key} className="sai-pu__desc">「{String(payload[f.key] ?? '')}」→「{draft[f.key]}」</p>
              ))}
              {origin === 'SOURCE_GROUNDED' && (
                <p className="sai-pu__muted">{english ? 'After this edit the text counts as your own statement, not as what the source says. The source stays linked.' : '修改後，這段文字會記為你自己的說法，不再算是來源原文的內容；來源連結仍會保留。'}</p>
              )}
            </div>
          )}
          <div className="sai-pu__actions">
            <button type="button" className="is-confirm" disabled={busy || !draftChanged} onClick={() => void saveEdit()}>
              {english ? 'Save edit' : '儲存修改'}
            </button>
            <button type="button" disabled={busy} onClick={() => { setDraft(null); setEditNote(null) }}>
              {english ? 'Cancel' : '取消'}
            </button>
          </div>
        </div>
      )}
      {editNote && <p className="sai-pu__muted" role="status">{editNote}</p>}

      {!supported ? (
        <p className="sai-pu__muted">
          {english ? 'This kind is not supported by this version of the interface; it is read-only here.' : '這個版本的介面還不支援這種知識類型，只能檢視。'}
        </p>
      ) : !governable ? (
        <p className="sai-pu__muted">
          {t('worldReview.changeRecordBoundary')}
        </p>
      ) : terminal ? (
        <p className="sai-pu__muted">
          {t('worldReview.terminalBoundary')}
        </p>
      ) : (
        <div className="sai-pu__actions">
          <button
            type="button"
            className="is-confirm"
            disabled={busy || draft !== null}
            onClick={() => void confirmShown()}
          >
            {english ? 'Confirm' : '確認'}
          </button>
          {editable.length > 0 && draft === null && (
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setEditNote(null)
                setDraft(Object.fromEntries(editable.map((f) => [f.key, String(payload[f.key] ?? '')])))
              }}
            >
              {english ? 'Edit before confirming' : '編輯後確認'}
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => void onDecide(candidate.id, 'reject')}
          >
            {english ? 'Reject' : '拒絕'}
          </button>
          <button type="button" disabled={busy} onClick={onClose}>{english ? 'Later' : '稍後再看'}</button>
        </div>
      )}

      <p className="sai-pu__caveat">
        {t('worldReview.adoptionBoundary')}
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
  // ADR-063: a confirmation that is not about the current claim is asked again.
  const reconfirm = Boolean(item.needs_reconfirmation)
  const terminal = (item.lifecycle === 'CONFIRMED' && !reconfirm) || item.lifecycle === 'REJECTED'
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
        <dd>{reconfirm ? '待重新確認' : item.lifecycle === 'CONFIRMED' ? '已確認' : item.lifecycle === 'REJECTED' ? '已拒絕' : '待確認'}</dd>
        <dt>來源</dt>
        <dd>{selfOriginLabel(item.origin)}</dd>
        <dt>為什麼 Sai 覺得這是關於我的</dt>
        <dd>{selfWhyText(item)}</dd>
      </dl>
      {(item.lifecycle === 'CANDIDATE' || reconfirm) && !terminal ? (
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
  const { t, i18n } = useTranslation('knowledge')
  const english = i18n.language.startsWith('en')
  const [renaming, setRenaming] = useState(false)
  const [renameValue, setRenameValue] = useState(domain.label)
  const relatedCount = graph?.placements.filter((p) => p.domain_ref === domain.id).length ?? 0
  const supportTypes = Object.keys(domain.origin_mix)
  const whyParts: string[] = []
  if (domain.explicit_user_named) whyParts.push(t('worldReview.domainExplicit'))
  if (domain.independence_groups.length >= 2) whyParts.push(t('worldReview.domainSources', { count: domain.independence_groups.length }))
  else if (domain.observation_count > 1) whyParts.push(t('worldReview.domainObservations', { count: domain.observation_count }))
  else if (!domain.explicit_user_named) whyParts.push(t('worldReview.domainSingleObservation'))
  if (whyParts.length === 0) whyParts.push(t('worldReview.domainStarting'))

  return (
    <aside className="sai-pu__inspector">
      <header>
        <div>
          <p className="sai-pu__eyebrow">{english ? t(domain.lifecycle === 'CONFIRMED' ? 'worldReview.statusConfirmed' : domain.lifecycle === 'REJECTED' ? 'worldReview.statusRejected' : 'worldReview.statusForming') : domainStatusLabel(domain.lifecycle)}</p>
          {renaming ? (
            <input
              className="sai-pu__rename-input"
              value={renameValue}
              onChange={(e) => setRenameValue(e.target.value)}
              aria-label={t('worldReview.domainName')}
            />
          ) : (
            <h3>{domain.label}</h3>
          )}
        </div>
        <button type="button" onClick={onClose} aria-label={t('worldReview.close')}>
          ×
        </button>
      </header>

      <dl className="sai-pu__meta">
        <dt>{t('worldReview.domainWhy')}</dt>
        <dd>{english ? whyParts.join(', ') + '.' : domainWhyText(domain)}</dd>
        <dt>{t('worldReview.observations')}</dt>
        <dd>{domain.observation_count}</dd>
        {supportTypes.length > 0 && (
          <>
            <dt>{t('worldReview.supportTypes')}</dt>
            <dd>{supportTypes.map((kind) => t(`worldReview.support.${kind}`, { defaultValue: t('worldReview.unknownSupport') })).join(english ? ', ' : '、')}</dd>
          </>
        )}
        <dt>{t('worldReview.relatedKnowledge')}</dt>
        <dd>{t('worldReview.relatedCount', { count: relatedCount })}</dd>
      </dl>

      {domain.lifecycle !== 'REJECTED' && (
        <div className="sai-pu__actions">
          {domain.lifecycle !== 'CONFIRMED' && (
            <button type="button" className="is-confirm" disabled={busy} onClick={onConfirm}>
              {t('worldReview.confirmDomain')}
            </button>
          )}
          <button type="button" disabled={busy} onClick={onReject}>
            {t('worldReview.reject')}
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
                {t('worldReview.saveName')}
              </button>
              <button type="button" disabled={busy} onClick={() => { setRenaming(false); setRenameValue(domain.label) }}>
                {t('worldReview.cancel')}
              </button>
            </>
          ) : (
            <button type="button" disabled={busy} onClick={() => setRenaming(true)}>
              {t('worldReview.rename')}
            </button>
          )}
        </div>
      )}

      <p className="sai-pu__caveat">
        {t('worldReview.domainBoundary')}
      </p>
    </aside>
  )
}

function GrowthHistoryList({ items }: { items: GrowthHistoryItem[] }) {
  const { t } = useTranslation('knowledge')
  return (
    <div className="sai-pu__history">
      <h4>{t('worldReview.history')}</h4>
      <ul>
        {items.map((item, i) => (
          <li key={item.record_id || `${item.kind}-${i}`}>
            <span className="sai-pu__mark">{item.mark}</span>
            <div>
              <p>
                {item.kind === 'strengthened'
                  ? t('worldReview.strengthened')
                  : item.kind === 'challenged'
                    ? t('worldReview.challenged')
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
                <p className="sai-pu__muted">{t('worldReview.changeReason')} {item.rationale}</p>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
