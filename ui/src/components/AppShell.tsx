import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  getSnapshot,
  setActiveUniverse,
  togglePause,
} from '../lib/api'
import { runtimeChat } from '../lib/runtimeApi'
import type { ChatMessage, SaiSnapshot, UniverseId } from '../types/sai'
import { CognitiveMap } from '../features/cognitive-map/CognitiveMap'
import { getInspector } from '../features/cognitive-map/graph-data'
import type { GraphNodeId } from '../features/cognitive-map/types'
import { ContextInspector } from '../features/inspector/ContextInspector'
import { SaiCommandLayer } from '../features/command/SaiCommandLayer'
import { SystemHUD } from '../features/system/SystemHUD'
import { eventsToTimeline, SaiTimeline } from '../features/timeline/SaiTimeline'

const UNIVERSE_NODE: Record<UniverseId, GraphNodeId> = {
  general: 'universe-general',
  coding: 'universe-coding',
  lol: 'universe-lol',
  marketing: 'universe-marketing',
}

function nowClock() {
  return new Date().toLocaleTimeString('en-GB', { hour12: false })
}

export function AppShell() {
  const { t } = useTranslation('common')
  const [snap, setSnap] = useState<SaiSnapshot | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>('universe-coding')
  const [drilledUniverse, setDrilledUniverse] = useState<GraphNodeId | null>(null)
  const [busy, setBusy] = useState(false)
  const [view, setView] = useState<'map' | 'activity' | 'memory'>('map')
  const [timelineActive, setTimelineActive] = useState<string | null>(null)
  const [scrubWorld, setScrubWorld] = useState<SaiSnapshot['world'] | null>(null)
  const [liveProvider, setLiveProvider] = useState<string | null>(null)
  const [liveFallback, setLiveFallback] = useState(false)
  const [preferredProvider, setPreferredProvider] = useState('openai')

  useEffect(() => {
    void getSnapshot().then(setSnap)
    void fetch('/__sai/ensure').catch(() => undefined)
  }, [])

  const timeline = useMemo(
    () => (snap ? eventsToTimeline(snap.events, snap.world) : []),
    [snap],
  )

  if (!snap) {
    return (
      <div className="sai-shell" style={{ display: 'grid', placeItems: 'center' }}>
        <span style={{ color: 'var(--sai-muted)', fontSize: 13 }}>{t('app.initializing')}</span>
      </div>
    )
  }

  const displayWorld = scrubWorld ?? snap.world
  const inspector = selectedId ? getInspector(selectedId) : null

  async function onSend(text: string) {
    const trimmed = text.trim()
    if (!trimmed) return
    setBusy(true)
    setSnap((prev) =>
      prev
        ? { ...prev, status: { ...prev.status, observation: 'thinking' } }
        : prev,
    )
    const user: ChatMessage = {
      id: `u-${Date.now()}`,
      role: 'user',
      text: trimmed,
      timestamp: nowClock(),
    }
    setSnap((prev) =>
      prev ? { ...prev, messages: [...prev.messages, user].slice(-40) } : prev,
    )
    try {
      // Prefer OpenAI via local Sai runtime (never call OpenAI from the browser)
      const result = await runtimeChat(trimmed, { provider: preferredProvider })
      const r = result.response
      const preferred =
        typeof r.metadata?.preferred_provider === 'string'
          ? r.metadata.preferred_provider
          : preferredProvider
      const saiText =
        r.text ||
        (r.errors?.length ? r.errors.join('; ') : '') ||
        (r.warnings?.length ? r.warnings.join('; ') : 'Empty response')
      const fellBack = Boolean(r.development_fallback || r.provider === 'mock')
      const prefix = fellBack
        ? `[${preferred} unavailable → ${r.provider || 'mock'}] `
        : r.provider
          ? `[${r.provider}] `
          : ''
      const hint =
        fellBack && r.warnings?.length
          ? `\n\n(${r.warnings[r.warnings.length - 1]})`
          : ''
      const sai: ChatMessage = {
        id: `s-${Date.now()}`,
        role: 'sai',
        text: `${prefix}${saiText}${hint}`,
        timestamp: nowClock(),
      }
      setLiveProvider(r.provider || null)
      setLiveFallback(Boolean(r.development_fallback || r.provider === 'mock'))
      setSnap((prev) => {
        if (!prev) return prev
        return {
          ...prev,
          messages: [...prev.messages, sai].slice(-40),
          model: {
            ...prev.model,
            name: r.model || r.provider || prev.model.name,
            provider: r.provider || prev.model.provider,
          },
          decision: {
            ...prev.decision,
            message: saiText.slice(0, 120),
          },
          status: {
            ...prev.status,
            observation: prev.status.status === 'paused' ? 'paused' : 'observing',
          },
          events: [
            {
              id: `e-${Date.now()}`,
              timestamp: nowClock(),
              label: `${preferredProvider} route · ${r.provider || 'unknown'}${r.development_fallback ? ' · fallback' : ''}`,
              kind: 'DECISION_CREATED',
            },
            ...prev.events,
          ].slice(0, 40),
        }
      })
    } catch (err) {
      setSnap((prev) => {
        if (!prev) return prev
        const withoutOptimistic = prev.messages.filter((m) => m.id !== user.id)
        return {
          ...prev,
          messages: withoutOptimistic,
          status: {
            ...prev.status,
            observation: prev.status.status === 'paused' ? 'paused' : 'observing',
          },
        }
      })
      throw err
    } finally {
      setBusy(false)
    }
  }

  async function onPause() {
    setSnap(await togglePause())
  }

  async function syncUniverseFromNode(id: string | null) {
    if (!id?.startsWith('universe-')) return
    const key = id.replace('universe-', '') as UniverseId
    if (['general', 'coding', 'lol', 'marketing'].includes(key)) {
      setSnap(await setActiveUniverse(key))
    }
  }

  return (
    <div className="sai-shell">
      <div className="sai-shell__atmosphere" />
      <div className="sai-shell__noise" />

      <CognitiveMap
        activeUniverse={displayWorld.activeUniverse}
        selectedId={selectedId}
        drilledUniverse={drilledUniverse}
        onSelect={(id) => {
          setSelectedId(id)
          setTimelineActive(null)
          setScrubWorld(null)
          void syncUniverseFromNode(id)
        }}
        onDrill={(id) => setDrilledUniverse(id)}
        observation={snap.status.observation}
        decisionNear={{
          nodeId: UNIVERSE_NODE[displayWorld.activeUniverse],
          message: snap.decision.message,
          confidence: snap.decision.confidence,
          level: snap.decision.interruption.replace('L0_', 'L0 '),
        }}
      />

      <SystemHUD
        online={snap.status.status !== 'offline'}
        activeUniverse={displayWorld.activeUniverse}
        observation={snap.status.observation}
        modelName={
          liveProvider
            ? liveFallback
              ? `${snap.model.name} · fallback`
              : snap.model.name
            : snap.model.name
        }
        view={view}
        onView={setView}
        onPause={() => void onPause()}
      />

      <SaiTimeline
        points={timeline}
        activeId={timelineActive}
        onSelect={(id) => {
          setTimelineActive(id)
          const point = timeline.find((p) => p.id === id)
          if (point?.world) setScrubWorld(point.world)
        }}
      />

      <ContextInspector open={Boolean(selectedId)} model={inspector} />

      {scrubWorld && (
        <div className="sai-scrub-banner">
          Scrubbing mind state @ {timelineActive} · {scrubWorld.system.activeApp} · Demo
          <button
            type="button"
            style={{
              marginLeft: 12,
              border: 0,
              background: 'transparent',
              color: 'var(--sai-accent)',
              cursor: 'pointer',
            }}
            onClick={() => {
              setScrubWorld(null)
              setTimelineActive(null)
            }}
          >
            Return live
          </button>
        </div>
      )}

      <SaiCommandLayer
        messages={snap.messages}
        busy={busy}
        contextUniverse={displayWorld.activeUniverse}
        guardianOn={snap.status.mode === 'guardian'}
        confidence={snap.decision.confidence}
        liveProvider={liveProvider}
        liveFallback={liveFallback}
        preferredProvider={preferredProvider}
        onPreferredProvider={setPreferredProvider}
        onSend={onSend}
      />
    </div>
  )
}
