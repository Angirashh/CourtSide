import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from 'react-router-dom'
import { MotionConfig } from 'framer-motion'
import { Toaster } from 'sonner'
import { router } from '@/routes/router'
import { AppErrorBoundary } from '@/components/app-error-boundary'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      retry: 1,
      refetchOnWindowFocus: true,
      // 'online' (the default, set explicitly here) pauses a query the instant the browser goes
      // offline instead of letting it burn through retries against a dead connection -- fetchStatus
      // flips to 'paused' rather than spinning in 'fetching', and whatever was on screen (cached
      // data, or nothing yet) just stays put until connectivity returns, at which point the paused
      // fetch resumes automatically. OfflineBanner's reconnect handler then force-refetches anything
      // still active so the UI doesn't wait on the next poll interval to catch up.
      networkMode: 'online',
    },
    mutations: {
      // Same reasoning as queries -- a score submission made while offline sits paused rather than
      // firing into the void and silently failing; see each write action's own `useOnlineStatus`
      // guard for the user-facing side of this (disabled button, explicit "you're offline" reason).
      networkMode: 'online',
    },
  },
})

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AppErrorBoundary>
        <MotionConfig reducedMotion="user">
          <RouterProvider router={router} />
        </MotionConfig>
      </AppErrorBoundary>
      <Toaster
        position="top-center"
        style={{ zIndex: 'var(--z-toast)' }}
        toastOptions={{
          style: {
            background: 'var(--color-ink-card)',
            color: 'var(--color-court-cream)',
            border: '1px solid rgba(255,255,255,0.1)',
            fontFamily: "'Hanken Grotesk', sans-serif",
          },
        }}
      />
    </QueryClientProvider>
  )
}
