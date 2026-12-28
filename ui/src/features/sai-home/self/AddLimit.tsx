import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Dialog } from '../../../components/Dialog'
import { Textarea } from '../../../components/Textarea'
import { runtimeAddContext } from '../../../lib/runtimeApi'
import type { Act } from './changes'

/** The length a corrected sentence may have, so every limit can be corrected later. */
const MAX = 400

/** 新增限制: the person writes a limit on their body. It is their own statement, so it counts from the next answer. */
export function AddLimit({ act }: { act: Act }) {
  const { t } = useTranslation('saiSelf')
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const limit = text.trim()
  const save = async () => {
    setBusy(true)
    const ok = await act(() => runtimeAddContext('CONSTRAINT', [...limit].slice(0, 40).join(''), limit, true), 'limit.added', 'limit.failed')
    setBusy(false)
    if (!ok) return
    setText('')
    setOpen(false)
  }
  return (
    <>
      <Button onClick={() => setOpen(true)}>{t('limit.add')}</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={t('limit.title')} closeLabel={t('close')}>
        <form onSubmit={(e) => { e.preventDefault(); void save() }}>
          <p className="sn-g-meta">{t('limit.hint')}</p>
          <label className="sn-self-field">{t('limit.field')}
            <Textarea className="sn-self-input" rows={3} maxLength={MAX} value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          <div className="sn-g-actions">
            <Button type="submit" variant="primary" disabled={!limit || busy}>{t('limit.save')}</Button>
            <Button variant="text" onClick={() => setOpen(false)}>{t('item.cancel')}</Button>
          </div>
        </form>
      </Dialog>
    </>
  )
}
