import { MoreHorizontal, Plus, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type Ref } from 'react'
import { useTranslation } from 'react-i18next'
import type { Conversation } from '../../home/useConversation'
import { Button } from '../../../components/Button'
import { Dialog } from '../../../components/Dialog'
import { IconButton } from '../../../components/IconButton'
import { Input } from '../../../components/Input'
import { Menu } from '../../../components/Menu'
import { RowButton } from '../../../components/RowButton'
import { useHighlights } from '../highlight/useHighlights'
import { useToast } from '../../../components/useToast'
import { filterThreads, groupThreads, threadDate } from './threadGroups'

/**
 * `onClose`: the list opens over the conversation on a narrow window; Escape and its close button call this.
 * `onPick` says whether the pick came from the keyboard.
 */
export function ThreadList({ conv, id, onPick, onClose, ref }: { conv: Conversation; id?: string; onPick?: (byKeyboard: boolean) => void; onClose?: () => void; ref?: Ref<HTMLElement> }) {
  const { t, i18n } = useTranslation('saiChat')
  const toast = useToast()
  const highlights = useHighlights()
  const [query, setQuery] = useState('')
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null)
  const [confirming, setConfirming] = useState<string | null>(null)
  // Enter or Escape unmounts the input; a blur that follows must not act a second time.
  const settled = useRef(false)
  const cancel = useRef<HTMLButtonElement>(null)
  const newButton = useRef<HTMLButtonElement>(null)
  // A rename ended by Enter or Escape unmounts the focused input; the focus goes back to that row's menu button.
  const refocus = useRef<string | null>(null)
  const groups = useMemo(() => groupThreads(filterThreads(conv.threads, query)), [conv.threads, query])

  const finishRename = (save: boolean) => {
    const r = renaming
    setRenaming(null)
    if (!r || settled.current) return
    settled.current = true
    if (save && r.title.trim() !== conv.threads.find((th) => th.id === r.id)?.title) void conv.renameThread(r.id, r.title)
  }

  const rowOf = (threadId: string) => [...(newButton.current?.closest('aside')?.querySelectorAll<HTMLElement>('.sn-chat-item') ?? [])].find((r) => r.dataset.thread === threadId)

  useEffect(() => {
    if (renaming || !refocus.current) return
    rowOf(refocus.current)?.querySelector<HTMLElement>('[aria-haspopup="menu"]')?.focus()
    refocus.current = null
  }, [renaming])

  // Runs after the Dialog's own focus effect (child effects run first), so the safe answer gets the focus.
  useEffect(() => {
    if (confirming) cancel.current?.focus()
  }, [confirming])
  const confirmTitle = conv.threads.find((th) => th.id === confirming)?.title || t('untitled')

  const remove = async (id: string) => {
    setConfirming(null)
    const kept = highlights.items.filter((e) => e.anchor?.kind === 'chat' && e.anchor.thread_id === id).length
    if (!(await conv.removeThread(id))) return
    // 新對話 is never remounted by the list reload that follows, unlike the next row.
    newButton.current?.focus()
    toast(kept ? t('list.deletedKeepsHighlights', { count: kept }) : t('list.deleted'))
    if (kept) void highlights.refresh()
  }

  return (
    <aside ref={ref} className="sn-chat-list" id={id} aria-label={t('list.label')}
      // The delete dialog is a child here but sits in a portal; its Escape is its own.
      onKeyDown={(e) => { if (onClose && e.key === 'Escape' && !e.nativeEvent.isComposing && e.currentTarget.contains(e.target as Node)) { e.stopPropagation(); onClose() } }}>
      <div className="sn-chat-list-top">
        <Button ref={newButton} onClick={(e) => { conv.startNewThread(); onPick?.(e.detail === 0) }}>
          <Plus size={15} strokeWidth={1.8} aria-hidden />
          {t('list.new')}
        </Button>
        {onClose && <IconButton label={t('list.close')} className="sn-chat-listclose" onClick={onClose}><X size={16} aria-hidden /></IconButton>}
      </div>
      <Input
        variant="search"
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
              if (renaming?.id === th.id) {
                return (
                  <Input
                    key={th.id}
                    autoFocus
                    value={renaming.title}
                    aria-label={t('list.rename')}
                    onFocus={() => {
                      settled.current = false
                    }}
                    onChange={(e) => setRenaming({ id: th.id, title: e.target.value })}
                    onKeyDown={(e) => {
                      if (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return
                      if (e.key === 'Enter' || e.key === 'Escape') refocus.current = th.id
                      // Without preventDefault, this Enter's activation lands on the refocused "…" and opens its menu.
                      if (e.key === 'Enter') { e.preventDefault(); finishRename(true) }
                      if (e.key === 'Escape') { e.stopPropagation(); finishRename(false) }
                    }}
                    onBlur={() => finishRename(true)}
                  />
                )
              }
              return (
                <div key={th.id} className="sn-chat-item" data-thread={th.id}>
                  <RowButton
                    className="sn-chat-item-title"
                    title={title}
                    onClick={(e) => { void conv.openThread(th.id); onPick?.(e.detail === 0) }}
                    aria-current={th.id === conv.threadId ? 'true' : undefined}
                  >
                    <span className="sn-chat-item-name">{title}</span>
                    <time className="sn-chat-item-date" dateTime={th.updated_at}>{threadDate(th.updated_at, i18n.language)}</time>
                  </RowButton>
                  <Menu
                    icon
                    label={t('list.more', { title })}
                    className="sn-chat-item-more"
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
      <Dialog
        open={confirming !== null}
        onClose={() => setConfirming(null)}
        title={t('list.deleteAsk')}
        closeLabel={t('list.cancel')}
        footer={
          <>
            <Button ref={cancel} variant="text" onClick={() => setConfirming(null)}>{t('list.cancel')}</Button>
            <Button variant="danger" onClick={() => confirming && void remove(confirming)}>{t('list.delete')}</Button>
          </>
        }
      >
        <p>{confirmTitle}</p>
      </Dialog>
    </aside>
  )
}
