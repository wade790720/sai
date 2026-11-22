import { lazy, Suspense, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { layerRoot } from '../../components/cx'

const GlobalSearchDialog = lazy(() => import('./GlobalSearchDialog').then((module) => ({ default: module.GlobalSearchDialog })))

export function SearchShortcut() {
  const [open, setOpen] = useState(false)

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setOpen(true)
      }
    }
    const onOpen = () => setOpen(true)
    window.addEventListener('keydown', onKey)
    window.addEventListener('sai:search', onOpen)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('sai:search', onOpen)
    }
  }, [])

  return open ? createPortal(
    <Suspense fallback={null}>
      <GlobalSearchDialog onClose={() => setOpen(false)} />
    </Suspense>,
    layerRoot(),
  ) : null
}
