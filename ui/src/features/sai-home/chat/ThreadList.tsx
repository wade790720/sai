import { MoreHorizontal, Plus } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Conversation } from '../../home/useConversation'
import { Menu } from '../../../components/Menu'
import { useHighlights } from '../highlight/HighlightStore'
import { useToast } from '../shell/Toast'
import { filterThreads, groupThreads } from './threadGroups'

/** The conversation history column: new, search, date groups, rename and delete in place. */
export function ThreadList({ conv }: { conv: Conversation }) {
  const { t } = useTranslation('saiChat')
  const toast = useToast()
  const highlights = useHighlights()
  const [query, setQuery] = useState('')
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null)
  const [confirming, setConfirming] = useState<string | null>(null)
  // Enter or Escape unmounts the input; a blur that follows must not act a second time.
  const settled = useRef(false)
  const groups = useMemo(() => groupThreads(filterThreads(conv.threads, query)), [conv.threads, query])

  const finishRename = (save: boolean) => {
    const r = renaming
    setRenaming(null)
    if (!r || settled.current) return
    settled.current = true
    // An unchanged or blank title is not a rename (renameThread ignores blank).
    if (save && r.title.trim() !== conv.threads.find((th) => th.id === r.id)?.title) void conv.renameThread(r.id, r.title)
  }

  const remove = async (id: string) => {
    setConfirming(null)
    // The runtime keeps a deleted chat's highlights (marked "source deleted"); say so, then re-read them.
    const kept = highlights.items.filter((e) => e.anchor?.kind === 'chat' && e.anchor.thread_id === id).length
    if (!(await conv.removeThread(id))) return
    toast(kept ? t('list.deletedKeepsHighlights', { count: kept }) : t('list.deleted'))
    if (kept) void highlights.refresh()
  }

  return (
    <aside className="sn-chat-list" aria-label={t('list.label')}>
      <button type="button" className="sn-chat-new" onClick={conv.startNewThread}>
        <Plus size={15} strokeWidth={1.8} aria-hidden />
        {t('list.new')}
      </button>
      <input
        className="sn-chat-search"
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder={t('list.search')}
        aria-label={t('list.search')}
      />
      {conv.threadsState.kind !== 'ready' ? null : conv.threads.length === 0 ? (
        <p className="sn-chat-list-empty">{t('list.empty')}</p>
      ) : groups.length === 0 ? (
        <p className="sn-chat-list-empty">{t('list.noMatch')}</p>
      ) : (
        groups.map((g) => (
          <section key={g.key} className="sn-chat-group" aria-label={t(`group.${g.key}`)}>
            <h3 className="sn-chat-group-label">{t(`group.${g.key}`)}</h3>
            {g.threads.map((th) => {
              const title = th.title || t('untitled')
              if (confirming === th.id) {
                return (
                  <div key={th.id} className="sn-chat-item is-confirm" role="group" aria-label={t('list.deleteAsk')}>
                    <b>{t('list.deleteAsk')}</b>
                    <span>{title}</span>
                    <div className="sn-chat-confirm-row">
                      <button type="button" onClick={() => setConfirming(null)}>{t('list.cancel')}</button>
                      <button type="button" className="is-danger" onClick={() => void remove(th.id)}>{t('list.delete')}</button>
                    </div>
                  </div>
                )
              }
              if (renaming?.id === th.id) {
                return (
                  <input
                    key={th.id}
                    className="sn-chat-item is-rename"
                    autoFocus
                    value={renaming.title}
                    aria-label={t('list.rename')}
                    onFocus={() => {
                      settled.current = false
                    }}
                    onChange={(e) => setRenaming({ id: th.id, title: e.target.value })}
                    onKeyDown={(e) => {
                      if (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return
                      if (e.key === 'Enter') finishRename(true)
                      if (e.key === 'Escape') finishRename(false)
                    }}
                    onBlur={() => finishRename(true)}
                  />
                )
              }
              return (
                <div key={th.id} className={`sn-chat-item${th.id === conv.threadId ? ' is-on' : ''}`}>
                  <button
                    type="button"
                    className="sn-chat-item-title"
                    title={title}
                    onClick={() => void conv.openThread(th.id)}
                    aria-current={th.id === conv.threadId ? 'true' : undefined}
                  >
                    {title}
                  </button>
                  <Menu
                    label={t('list.more', { title })}
                    triggerClass="sn-chat-item-more"
                    menuClass="sn-chat-menu"
                    items={[
                      { key: 'rename', label: t('list.rename'), onSelect: () => setRenaming({ id: th.id, title: th.title }) },
                      { key: 'delete', label: t('list.delete'), onSelect: () => setConfirming(th.id), danger: true },
                    ]}
                  >
                    <MoreHorizontal size={15} strokeWidth={1.8} aria-hidden />
                  </Menu>
                </div>
              )
            })}
          </section>
        ))
      )}
    </aside>
  )
}
