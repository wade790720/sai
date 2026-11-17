import { MoreHorizontal, Plus } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Conversation } from '../../home/useConversation'
import { Button } from '../../../components/Button'
import { Dialog } from '../../../components/Dialog'
import { Input } from '../../../components/Input'
import { Menu } from '../../../components/Menu'
import { RowButton } from '../../../components/RowButton'
import { useHighlights } from '../highlight/HighlightStore'
import { useToast } from '../../../components/Toast'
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
  const cancel = useRef<HTMLButtonElement>(null)
  const newButton = useRef<HTMLButtonElement>(null)
  const groups = useMemo(() => groupThreads(filterThreads(conv.threads, query)), [conv.threads, query])

  const finishRename = (save: boolean) => {
    const r = renaming
    setRenaming(null)
    if (!r || settled.current) return
    settled.current = true
    // An unchanged or blank title is not a rename (renameThread ignores blank).
    if (save && r.title.trim() !== conv.threads.find((th) => th.id === r.id)?.title) void conv.renameThread(r.id, r.title)
  }

  // A delete asks first; the safe answer has the focus. This runs after the Dialog's own focus effect.
  useEffect(() => {
    if (confirming) cancel.current?.focus()
  }, [confirming])
  const confirmTitle = conv.threads.find((th) => th.id === confirming)?.title || t('untitled')

  const remove = async (id: string) => {
    setConfirming(null)
    // The runtime keeps a deleted chat's highlights (marked "source deleted"); say so, then re-read them.
    const kept = highlights.items.filter((e) => e.anchor?.kind === 'chat' && e.anchor.thread_id === id).length
    if (!(await conv.removeThread(id))) return
    // The deleted row's 「⋯」 is gone with it; a keyboard user keeps a place in the list.
    newButton.current?.focus()
    toast(kept ? t('list.deletedKeepsHighlights', { count: kept }) : t('list.deleted'))
    if (kept) void highlights.refresh()
  }

  return (
    <aside className="sn-chat-list" aria-label={t('list.label')}>
      <Button ref={newButton} onClick={conv.startNewThread}>
        <Plus size={15} strokeWidth={1.8} aria-hidden />
        {t('list.new')}
      </Button>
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
                      if (e.key === 'Enter') finishRename(true)
                      if (e.key === 'Escape') finishRename(false)
                    }}
                    onBlur={() => finishRename(true)}
                  />
                )
              }
              return (
                <div key={th.id} className="sn-chat-item">
                  <RowButton
                    className="sn-chat-item-title"
                    title={title}
                    onClick={() => void conv.openThread(th.id)}
                    aria-current={th.id === conv.threadId ? 'true' : undefined}
                  >
                    {title}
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
