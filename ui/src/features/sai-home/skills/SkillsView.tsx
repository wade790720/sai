import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  RuntimeHttpError,
  runtimeDeleteSkill,
  runtimeDraftSkill,
  runtimeExportSkill,
  runtimeImportSkill,
  runtimeInstallSkill,
  runtimeSaveGrownSkill,
  runtimeSetSkillEnabled,
  runtimeSkill,
  runtimeSkillTrial,
  runtimeSkills,
  type SkillSummary,
  type SkillTrialCase,
  type SkillView,
} from '../../../lib/runtimeApi'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { useToast } from '../shell/Toast'
import { charCount, composeSkillMd, DESCRIPTION_MAX, errorKey, PACKAGE_MAX_BYTES, parseSkillMd, skillBody, toBase64, validateSkill, type SkillDraft } from './model'
import '../growth/growth.css'
import './skills.css'

const codeOf = (e: unknown) => (e instanceof RuntimeHttpError ? e.code : null)
const kb = (n: number) => (n < 1024 ? `${n} B` : `${(n / 1024).toFixed(1)} KB`)

/** Who is editing what: a draft from a Pattern, or a new revision of a grown skill. */
type Editing = { patternId: string; replaces: SkillView | null; draft: SkillDraft | null; error: string | null }

/**
 * Skills (ADR-068): Claude-compatible SKILL.md packages, added by the person
 * (INSTALLED) or grown from a confirmed Pattern (GROWN). Every state change is
 * the person's click. Sai never runs anything in a skill.
 */
export function SkillsView({ initialSkill, growFrom }: { initialSkill?: string | null; growFrom?: string | null }) {
  const { t } = useTranslation('saiSkills')
  const [list, setList] = useState<SkillSummary[] | null>(null)
  const [selected, setSelected] = useState<string | null>(initialSkill ?? null)
  const [detail, setDetail] = useState<SkillView | null>(null)
  const [detailError, setDetailError] = useState<{ id: string; key: string } | null>(null)
  const [editing, setEditing] = useState<Editing | null>(growFrom ? { patternId: growFrom, replaces: null, draft: null, error: null } : null)

  const load = useCallback(() => runtimeSkills().then(setList, () => setList([])), [])
  useEffect(() => { void load() }, [load])

  useEffect(() => {
    if (!selected) return
    let alive = true
    runtimeSkill(selected).then(
      (d) => { if (alive) setDetail(d) },
      (e) => { if (alive) { setDetail(null); setDetailError({ id: selected, key: errorKey(codeOf(e)) }) } },
    )
    return () => { alive = false }
  }, [selected])

  // The draft writes nothing on the runtime; the person edits it before anything is saved.
  useEffect(() => {
    if (!growFrom) return
    let alive = true
    runtimeDraftSkill(growFrom).then(
      (md) => { if (alive) { const d = parseSkillMd(md); setEditing((e) => e && { ...e, draft: d, error: d ? null : 'editor.unreadable' }) } },
      (err) => { if (alive) setEditing((e) => e && { ...e, error: errorKey(codeOf(err)) }) },
    )
    return () => { alive = false }
  }, [growFrom])

  const show = (s: SkillView) => { setEditing(null); setSelected(s.id); setDetail(s); void load() }
  const groups: [string, SkillSummary[]][] = list ? [
    ['groups.pending', list.filter((s) => s.status === 'PENDING_REVIEW')],
    ['groups.installed', list.filter((s) => s.status !== 'PENDING_REVIEW' && s.source.kind === 'INSTALLED')],
    ['groups.grown', list.filter((s) => s.status !== 'PENDING_REVIEW' && s.source.kind === 'GROWN')],
  ] : []

  return (
    <div className="sn-s" style={{ ['--cs' as string]: PALETTES[readTheme()].skills }}>
      <header className="sn-g-head">
        <h1>{t('title')}</h1>
        <p>{t('subtitle')}</p>
      </header>
      <p className="sn-s-boundary" role="note">{t('boundary')}</p>

      <div className="sn-s-body">
        <div className="sn-s-side">
          <ImportBox onImported={show} />
          <section className="sn-s-card" aria-label={t('title')}>
            {list === null ? null : list.length === 0 ? <p className="sn-s-empty">{t('groups.empty')}</p> : groups.filter(([, xs]) => xs.length).map(([label, xs]) => (
              <div key={label} className="sn-s-group">
                <h3>{t(label)}</h3>
                {xs.map((s) => (
                  <button key={s.id} type="button" className={`sn-s-row ${selected === s.id && !editing ? 'on' : ''}`} aria-current={selected === s.id && !editing ? 'true' : undefined} onClick={() => { setEditing(null); setSelected(s.id) }}>
                    <b>{s.name}</b>
                    <span className="sn-s-chips"><StatusChip status={s.status} />{s.has_scripts && <span className="sn-s-chip warn">{t('scripts.chip')}</span>}</span>
                    <small>{s.description}</small>
                  </button>
                ))}
              </div>
            ))}
          </section>
        </div>

        <div className="sn-s-main">
          {editing ? (
            <SkillEditor key={editing.replaces?.id ?? editing.patternId} editing={editing} onCancel={() => setEditing(null)} onSaved={show} />
          ) : detail && detail.id === selected ? (
            <SkillDetail key={`${detail.id}:${detail.revision}`} skill={detail} onChanged={show}
              onDeleted={() => { setSelected(null); setDetail(null); void load() }}
              onEdit={(s) => setEditing({ patternId: s.source.pattern_id ?? '', replaces: s, draft: parseSkillMd(s.skill_md), error: parseSkillMd(s.skill_md) ? null : 'editor.unreadable' })} />
          ) : (
            <section className="sn-s-card">{(() => {
              const err = detailError?.id === selected ? detailError.key : null
              return <p className="sn-s-empty" role={err ? 'alert' : undefined}>{t(err ?? (selected ? 'detail.loading' : 'detail.pick'))}</p>
            })()}</section>
          )}
        </div>
      </div>
    </div>
  )
}

function StatusChip({ status }: { status: SkillSummary['status'] }) {
  const { t } = useTranslation('saiSkills')
  return <span className={`sn-s-chip st-${status.toLowerCase()}`}>{t(`status.${status}`)}</span>
}

/** Pick or drop a skill .zip; the runtime stores it as PENDING_REVIEW and answers with the full content. */
function ImportBox({ onImported }: { onImported: (s: SkillView) => void }) {
  const { t } = useTranslation('saiSkills')
  const input = useRef<HTMLInputElement>(null)
  const [state, setState] = useState<{ busy?: boolean; over?: boolean; error?: string; done?: boolean }>({})

  const read = async (file: File | undefined) => {
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.zip')) { setState({ error: errorKey('not_a_zip') }); return }
    if (file.size > PACKAGE_MAX_BYTES) { setState({ error: errorKey('package_too_large') }); return }
    setState({ busy: true })
    try {
      const skill = await runtimeImportSkill(toBase64(new Uint8Array(await file.arrayBuffer())))
      setState({ done: true })
      onImported(skill)
    } catch (e) {
      setState({ error: errorKey(codeOf(e)) })
    }
    if (input.current) input.current.value = ''
  }

  return (
    <section
      className={`sn-s-card sn-s-import ${state.over ? 'over' : ''}`}
      aria-label={t('import.title')}
      onDragOver={(e) => { if (Array.from(e.dataTransfer.types).includes('Files')) { e.preventDefault(); setState((s) => ({ ...s, over: true })) } }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setState((s) => ({ ...s, over: false })) }}
      onDrop={(e) => { e.preventDefault(); setState({}); void read(e.dataTransfer.files[0]) }}
    >
      <h3>{t('import.title')}</h3>
      <p className="sn-s-empty">{state.over ? t('import.drop') : t('import.hint')}</p>
      <input ref={input} type="file" accept=".zip,application/zip" hidden onChange={(e) => void read(e.target.files?.[0])} data-testid="skill-zip" />
      <div className="sn-g-actions">
        <button type="button" onClick={() => input.current?.click()} disabled={state.busy}>{state.busy ? t('import.reading') : t('import.choose')}</button>
      </div>
      {state.error && <p className="sn-s-error" role="alert">{t(state.error)}</p>}
      {state.done && <p className="sn-s-ok" role="status">{t('import.done')}</p>}
    </section>
  )
}

/** The whole skill as the person will install it, with every action they can take on it. */
function SkillDetail({ skill, onChanged, onDeleted, onEdit }: {
  skill: SkillView
  onChanged: (s: SkillView) => void
  onDeleted: () => void
  onEdit: (s: SkillView) => void
}) {
  const { t } = useTranslation('saiSkills')
  const toast = useToast()
  const [confirm, setConfirm] = useState<'install' | 'delete' | null>(null)
  const [raw, setRaw] = useState(false)
  const [trial, setTrial] = useState<SkillTrialCase[] | null>(null)
  const [busy, setBusy] = useState(false)

  const run = async <T,>(fn: () => Promise<T>, done: (r: T) => void) => {
    setBusy(true)
    try { done(await fn()) } catch (e) { toast(t(errorKey(codeOf(e)))) }
    setBusy(false)
    setConfirm(null)
  }
  const exportZip = () => run(() => runtimeExportSkill(skill.id), (blob) => {
    const url = URL.createObjectURL(blob)
    const a = Object.assign(document.createElement('a'), { href: url, download: `${skill.name}.zip` })
    a.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  })

  return (
    <section className="sn-s-card sn-s-detail" aria-label={skill.name}>
      <div className="sn-s-d-top">
        <h2>{skill.name}</h2>
        <StatusChip status={skill.status} />
        <span className="sn-s-chip">{t(`source.${skill.source.kind}`)}</span>
        <span className="sn-s-meta">{t('detail.version', { n: skill.revision })}</span>
      </div>
      <p className="sn-s-desc">{skill.description}</p>
      {skill.has_scripts && <p className="sn-s-scripts" role="note">{t('scripts.notice')}</p>}

      <div className="sn-g-actions">
        {skill.status === 'PENDING_REVIEW' && <button type="button" className="primary" disabled={busy} onClick={() => setConfirm('install')}>{t('actions.install')}</button>}
        {skill.status === 'ENABLED' && <button type="button" disabled={busy} onClick={() => void run(() => runtimeSetSkillEnabled(skill.id, false), (s) => { toast(t('toast.disabled')); onChanged(s) })}>{t('actions.disable')}</button>}
        {skill.status === 'DISABLED' && <button type="button" disabled={busy} onClick={() => void run(() => runtimeSetSkillEnabled(skill.id, true), (s) => { toast(t('toast.enabled')); onChanged(s) })}>{t('actions.enable')}</button>}
        {skill.source.kind === 'GROWN' && <button type="button" disabled={busy} onClick={() => void run(() => runtimeSkillTrial(skill.id), setTrial)}>{t('actions.try')}</button>}
        {skill.source.kind === 'GROWN' && skill.source.pattern_id && <button type="button" disabled={busy} onClick={() => onEdit(skill)}>{t('actions.edit')}</button>}
        <button type="button" disabled={busy} onClick={() => void exportZip()}>{t('actions.export')}</button>
        <button type="button" disabled={busy} onClick={() => setConfirm('delete')}>{t('actions.delete')}</button>
      </div>

      {confirm && (
        <div className={`sn-s-confirm ${confirm}`} role="group" aria-label={t(confirm === 'install' ? 'actions.install' : 'actions.delete')}>
          <p>{t(confirm === 'install' ? 'actions.installConfirm' : 'actions.deleteConfirm')}</p>
          <div className="sn-g-actions">
            {confirm === 'install'
              ? <button type="button" className="primary" disabled={busy} onClick={() => void run(() => runtimeInstallSkill(skill.id), (s) => { toast(t('toast.installed')); onChanged(s) })}>{t('actions.installYes')}</button>
              : <button type="button" className="danger" disabled={busy} onClick={() => void run(() => runtimeDeleteSkill(skill.id), () => { toast(t('toast.deleted')); onDeleted() })}>{t('actions.deleteYes')}</button>}
            <button type="button" onClick={() => setConfirm(null)}>{t('actions.cancel')}</button>
          </div>
        </div>
      )}

      {trial && (
        <div className="sn-s-trial" aria-label={t('trial.title')} role="region">
          <h3>{t('trial.title')}</h3>
          {trial.length === 0 ? <p className="sn-s-empty">{t('trial.none')}</p> : trial.map((c) => (
            <div key={c.id} className="sn-s-trial-row"><b>{c.title}</b><span className="sn-s-meta">{t('trial.shared', { count: c.shared_tokens })}</span><p>{c.content}</p></div>
          ))}
          <p className="sn-g-note">{t('trial.note')}</p>
        </div>
      )}

      <div className="sn-s-tabs" role="radiogroup" aria-label={t('detail.view')}>
        <button type="button" role="radio" aria-checked={!raw} onClick={() => setRaw(false)}>{t('detail.rendered')}</button>
        <button type="button" role="radio" aria-checked={raw} onClick={() => setRaw(true)}>{t('detail.raw')}</button>
      </div>
      {raw ? <pre className="sn-s-raw">{skill.skill_md}</pre> : (
        <div className="sn-s-md">
          {/* Untrusted text: no raw HTML, no images (no outbound loads), links shown as text only. */}
          <ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml disallowedElements={['img']} unwrapDisallowed components={{ a: ({ children }) => <span className="sn-s-link">{children}</span> }}>
            {skillBody(skill.skill_md)}
          </ReactMarkdown>
        </div>
      )}

      <h3 className="sn-s-files-h">{t('detail.files')}</h3>
      <ul className="sn-s-files">
        {skill.files.map((f) => (
          <li key={f.path}><code>{f.path}</code><span>{kb(f.size)}</span>{f.script && <span className="sn-s-chip warn">{t('detail.script')}</span>}</li>
        ))}
      </ul>
    </section>
  )
}

/** The skill-creator path: name, when to use it, and the guidance, checked against the SKILL.md limits as the person types. */
function SkillEditor({ editing, onCancel, onSaved }: { editing: Editing; onCancel: () => void; onSaved: (s: SkillView) => void }) {
  const { t } = useTranslation('saiSkills')
  const toast = useToast()
  const [d, setD] = useState<SkillDraft | null>(editing.draft)
  const [busy, setBusy] = useState(false)
  // The draft arrives after the first render when it comes from POST /draft.
  const [seen, setSeen] = useState(editing.draft)
  if (seen !== editing.draft) { setSeen(editing.draft); setD(editing.draft) }
  const problems = d ? validateSkill(d) : []
  const title = editing.replaces ? t('editor.titleEdit', { name: editing.replaces.name }) : t('editor.title')

  const save = async () => {
    if (!d || problems.length) return
    setBusy(true)
    try {
      const s = await runtimeSaveGrownSkill(composeSkillMd(d), editing.patternId, editing.replaces?.id)
      toast(t('toast.saved'))
      onSaved(s)
    } catch (e) {
      toast(t(errorKey(codeOf(e))))
    }
    setBusy(false)
  }

  return (
    <section className="sn-s-card sn-s-editor" aria-label={title}>
      <h2>{title}</h2>
      {editing.error ? <p className="sn-s-error" role="alert">{t(editing.error)}</p> : !d ? <p className="sn-s-empty">{t('editor.loading')}</p> : (
        <>
          <p className="sn-s-empty">{t('editor.intro')}</p>
          <label className="sn-s-field"><span>{t('editor.name')}</span>
            <input value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} spellCheck={false} aria-invalid={problems.some((p) => p.startsWith('name'))} />
            <small>{t('editor.nameHint')}</small>
          </label>
          <label className="sn-s-field"><span>{t('editor.description')}</span>
            <textarea rows={3} value={d.description} onChange={(e) => setD({ ...d, description: e.target.value })} aria-invalid={problems.some((p) => p.startsWith('description'))} />
            <small className={charCount(d.description) > DESCRIPTION_MAX ? 'over' : ''}>{t('editor.descriptionHint', { count: charCount(d.description) })}</small>
          </label>
          <label className="sn-s-field"><span>{t('editor.body')}</span>
            <textarea rows={14} className="mono" value={d.body} onChange={(e) => setD({ ...d, body: e.target.value })} aria-invalid={problems.includes('bodyLarge')} />
          </label>
          {problems.length > 0 && <ul className="sn-s-problems" role="alert">{problems.map((p) => <li key={p}>{t(`editor.problems.${p}`)}</li>)}</ul>}
          <p className="sn-g-note">{t('editor.trialAfter')}</p>
        </>
      )}
      <div className="sn-g-actions">
        {d && !editing.error && <button type="button" className="primary" disabled={busy || problems.length > 0} onClick={() => void save()}>{t('editor.save')}</button>}
        <button type="button" onClick={onCancel}>{t('editor.cancel')}</button>
      </div>
    </section>
  )
}
