import { Component, type ErrorInfo, type ReactNode } from 'react'
import { RotateCw, TriangleAlert } from 'lucide-react'
import { Button } from '@/components/ui/button'

interface Props {
  children: ReactNode
}

interface State {
  hasError: boolean
}

// Last-resort net for a render crash anywhere in the tree -- react-router's own errorElement
// only catches errors thrown while a route is rendering, not ones from providers/context above
// the router (Toaster, MotionConfig) or ones react-router itself can't attribute to a route.
// A class component is still the only way to catch this in React; there's no hook equivalent.
export class AppErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false }

  static getDerivedStateFromError(): State {
    return { hasError: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Unhandled render error', error, info.componentStack)
  }

  render() {
    if (!this.state.hasError) return this.props.children

    return (
      <div className="flex min-h-svh flex-col items-center justify-center gap-4 bg-ink px-6 text-center">
        <div className="flex size-14 items-center justify-center rounded-full bg-white/10 text-danger">
          <TriangleAlert className="size-7" aria-hidden="true" />
        </div>
        <div className="space-y-1.5">
          <p className="font-display text-xl text-court-cream">Something went wrong</p>
          <p className="max-w-sm text-sm text-court-cream/60">
            Courtside hit a snag. Reloading usually fixes it, and nothing you've already scored or saved is lost.
          </p>
        </div>
        <Button className="h-11" onClick={() => window.location.reload()}>
          <RotateCw className="size-4" aria-hidden="true" />
          Reload
        </Button>
      </div>
    )
  }
}
