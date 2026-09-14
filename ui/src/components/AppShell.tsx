import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  getSnapshot,
  sendCommand,
  setActiveUniverse,
  togglePause,
} from '../lib/api'
import type { SaiSnapshot, UniverseId } from '../types/sai'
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

export function AppShell() {
  const { t } = useTranslation('common')
  const [snap, setSnap] = useState<SaiSnapshot | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>('universe-coding')
  const [drilledUniverse, setDrilledUniverse] = useState<GraphNodeId | null>(null)
  const [busy, setBusy] = useState(false)
  const [view, setView] = useState<'map' | 'activity' | 'memory'>('map')
  const [timelineActive, setTimelineActive] = useState<string | null>(null)
  const [scrubWorld, setScrubWorld] = useState<SaiSnapshot['world'] | null>(null)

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
    setBusy(true)
    setSnap((prev) =>
      prev
        ? { ...prev, status: { ...prev.status, observation: 'thinking' } }
        : prev,
    )
    try {
      const result = await sendCommand(text)
      setSnap(result.snapshot)
    } catch (err) {
      setSnap((prev) =>
        prev
          ? {
              ...prev,
              status: {
                ...prev.status,
                observation: prev.status.status === 'paused' ? 'paused' : 'observing',
              },
            }
          : prev,
      )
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
        modelName={snap.model.name}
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
        onSend={onSend}
      />
    </div>
  )
}
