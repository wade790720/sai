import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Dialog } from '../../../components/Dialog'
import { runtimeDamagedRecords, runtimeRemoveDamagedRecord, type DamagedRecord } from '../../../lib/runtimeApi'

/** The import records nothing can repair. Removing one ends its messages for a person without the original files. */
export function DamagedRecords({ onRemoved }: { onRemoved: () => void }) {
  const { t } = useTranslation('saiSetup')
  const [records, setRecords] = useState<DamagedRecord[]>([])
  const [asking, setAsking] = useState<DamagedRecord | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const cancel = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    let alive = true
    runtimeDamagedRecords().then((found) => { if (alive) setRecords(found) }).catch(() => {})
    return () => { alive = false }
  }, [])
  useEffect(() => { if (asking) cancel.current?.focus() }, [asking])

  const remove = async (file: string) => {
    setBusy(true)
    setFailed(false)
    try {
      setRecords(await runtimeRemoveDamagedRecord(file))
      setAsking(null)
      onRemoved()
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }
  const close = () => { setAsking(null); setFailed(false) }
  const names = (record: DamagedRecord) => record.documents.join(t('archive.listMark'))

  if (records.length === 0) return null
  return (
    <div className="sn-set-archive__damaged" data-testid="archive-damaged-records">
      <p>{t('archive.damaged.lead')}</p>
      {records.map((record) => (
        <div key={record.file} className="sn-set-row">
          <div>
            <b>{record.file}</b>
            {record.documents.length > 0 && <span>{names(record)}</span>}
          </div>
          <Button onClick={() => setAsking(record)}>{t('archive.damaged.remove')}</Button>
        </div>
      ))}
      <Dialog open={asking !== null} onClose={close} closeLabel={t('archive.damaged.cancel')}
        title={t('archive.damaged.ask')}
        footer={<>
          <Button variant="text" ref={cancel} onClick={close}>{t('archive.damaged.cancel')}</Button>
          <Button variant="danger" disabled={busy} onClick={() => void remove(asking!.file)}>{t('archive.damaged.remove')}</Button>
        </>}>
        {asking && <>
          <ul>
            <li>{t('archive.damaged.record', { file: asking.file })}</li>
            {asking.documents.length > 0 && <li>{t('archive.damaged.documents', { count: asking.documents.length, names: names(asking) })}</li>}
          </ul>
          <p>{t('archive.damaged.stays')}</p>
          <p>{t('archive.damaged.undo')}</p>
          {failed && <p className="sn-set-reason" role="alert">{t('archive.damaged.failed')}</p>}
        </>}
      </Dialog>
    </div>
  )
}
