import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { registerSW } from 'virtual:pwa-register'
import { toast } from 'sonner'
import './index.css'
import App from './App.tsx'

// After a new deploy, a tab left open (or one loading from a stale cached index.html) can still
// ask for a route chunk whose hashed filename no longer exists -- Vite fires this event instead
// of letting that surface as an opaque "not a valid JavaScript MIME type" crash. Reloading picks
// up the current index.html and its matching chunk hashes. Guarded by a one-shot sessionStorage
// flag so a genuinely broken deploy fails loudly instead of reload-looping forever.
window.addEventListener('vite:preloadError', () => {
  const key = 'courtside:reloaded-after-preload-error'
  if (sessionStorage.getItem(key)) return
  sessionStorage.setItem(key, '1')
  window.location.reload()
})

// Precaches the app shell (JS/CSS/fonts/icons) so a repeat visit, or the PWA opened straight from
// a home-screen icon, still loads with zero bars in a sports hall -- see vite.config.ts for what's
// actually cached (never anything under /api/). `registerType: 'prompt'` there means a newly
// available version surfaces as a dismissible toast rather than an unannounced reload that could
// drop whatever an operator is mid-typing into a score dialog.
const updateSW = registerSW({
  onNeedRefresh() {
    toast('A new version of Courtside is available.', {
      duration: Infinity,
      action: { label: 'Reload', onClick: () => updateSW(true) },
    })
  },
  onOfflineReady() {
    toast.success('Courtside is ready to work offline.')
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
