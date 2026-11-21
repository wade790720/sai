import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { I18nextProvider } from 'react-i18next'
import './i18n'
import i18n from './i18n'
import './index.css'
import App from './App.tsx'

// Text that is measured (the star map labels) must see the shipped fonts, not the fallback they swap in for: draw once they loaded, or after 3 s.
const fontsLoaded = Promise.all([['400 1em Inter', 'A'], ['400 1em "Noto Sans TC"', '中'], ['400 1em "JetBrains Mono"', '0']].map(([font, text]) => document.fonts.load(font, text)))
await Promise.race([fontsLoaded, new Promise((done) => setTimeout(done, 3000))]).catch(() => {})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <I18nextProvider i18n={i18n}>
      <App />
    </I18nextProvider>
  </StrictMode>,
)
