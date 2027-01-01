import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Pencil } from 'lucide-react'
import { Button } from '../../../components/Button'
import { IconButton } from '../../../components/IconButton'
import { Input } from '../../../components/Input'
import { Link } from '../../../components/Link'
import { Tooltip } from '../../../components/Tooltip'

/** The name of a page with its rename. `note` says why the person should choose a name: then the same name counts as chosen too. */
export function RenameTitle({ name, maxLength, note, save, onRenamed }: {
  name: string
  maxLength: number
  note?: string
  save: (name: string) => Promise<unknown>
  onRenamed: () => void
}) {
  const { t } = useTranslation('saiShell')
  const [renaming, setRenaming] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  const rename = async () => {
    if (renaming === null || !renaming.trim()) return
    if (renaming.trim() === name && !note) { setRenaming(null); return }
    setFailed(false)
    try { await save(renaming.trim()); setRenaming(null); onRenamed() } catch { setFailed(true) }
  }
  return <>
    {renaming !== null
      ? (
        <form onSubmit={(e) => { e.preventDefault(); void rename() }}>
          <h1 className="ttl"><Input className="lrn" data-testid="v85-rename-input" aria-label={t('library.renameLabel')} value={renaming} maxLength={maxLength} autoFocus
            onChange={(e) => setRenaming(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setRenaming(null) } }} /></h1>
          <div className="opts opts--under-title">
            <Button variant="primary" type="submit" data-testid="v85-rename-save" disabled={!renaming.trim()}>{t('library.renameSave')}</Button>
            <Button variant="text" onClick={() => setRenaming(null)}>{t('library.cancel')}</Button>
          </div>
        </form>
      )
      : (
        <h1 className="ttl">
          {name}
          <Tooltip label={t('library.rename')}>
            <IconButton data-testid="v85-rename" label={t('library.rename')} onClick={() => setRenaming(name)}><Pencil size={16} aria-hidden="true" /></IconButton>
          </Tooltip>
        </h1>
      )}
    {note && <p className="why" data-testid="v85-rename-note">{note}{renaming === null && <> <Link data-testid="v85-rename-now" onClick={() => setRenaming(name)}>{t('library.rename')}</Link></>}</p>}
    {failed && <p className="lerr" role="alert">{t('library.renameFailed', { max: maxLength })}</p>}
  </>
}
