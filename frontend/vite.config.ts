import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'
import { VitePWA } from 'vite-plugin-pwa'
import path from 'path'
import { fileURLToPath } from 'url'

const dirname = path.dirname(fileURLToPath(import.meta.url))

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      // `manifest.webmanifest` is already hand-authored in public/ (PWA basics, courtside-mobile-
      // reliability gap 3) and linked from index.html -- don't let the plugin generate a second one.
      manifest: false,
      // We call registerSW ourselves (see main.tsx) so a new version surfaces as a dismissible
      // toast with a Reload action instead of silently swapping the app out from under someone
      // mid-score-entry (the default `injectRegister` + `autoUpdate` combination would do that).
      injectRegister: false,
      registerType: 'prompt',
      // Never intercept fetches in dev -- this app is mostly tested live over LAN on a phone
      // (see CLAUDE.md), and a dev-mode service worker caching half-built HMR output is a much
      // worse failure mode than just not having offline support while developing.
      devOptions: { enabled: false },
      workbox: {
        // The whole built app shell -- JS/CSS bundles, fonts, icons, the manifest -- so a repeat
        // visit (or the PWA opened straight from a home-screen icon) loads even with zero bars in
        // a sports hall. Deliberately does NOT list anything under /api/: match failures there
        // must surface as real network errors for the offline-handling gap (OfflineBanner, paused
        // queries, disabled writes) to react to, never a stale cached score.
        globPatterns: ['**/*.{js,css,html,woff2,svg,png,ico,webmanifest}'],
        // SPA routes all fall back to the cached shell when offline; API calls are never
        // `navigate`-mode requests, so excluding them here is belt-and-suspenders, not load-bearing.
        navigateFallbackDenylist: [/^\/api\//],
      },
    }),
  ],
  resolve: {
    alias: {
      '@': path.resolve(dirname, './src'),
    },
  },
  server: {
    port: 5173,
    host: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
