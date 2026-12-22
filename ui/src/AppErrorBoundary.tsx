import { Component, type ErrorInfo, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from './components/Button'
import { EmptyState } from './components/EmptyState'

function Crashed() {
  const { t } = useTranslation('common')
  return (
    <EmptyState title={t('app.crashed')} action={<Button variant="primary" onClick={() => window.location.reload()}>{t('app.reload')}</Button>} />
  )
}

/** Without a boundary React removes the whole page when a screen throws while drawing. This one shows what happened and a reload button. */
export class AppErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(error, info.componentStack)
  }

  render() {
    return this.state.failed ? <Crashed /> : this.props.children
  }
}
