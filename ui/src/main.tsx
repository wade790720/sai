import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { I18nextProvider } from 'react-i18next'
import i18n, { i18nReady } from './i18n'
import './index.css'
import App from './App.tsx'

// An English start waits for its strings so the first paint is not raw keys.
void i18nReady.then(() => createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <I18nextProvider i18n={i18n}>
      <App />
    </I18nextProvider>
  </StrictMode>,
))
