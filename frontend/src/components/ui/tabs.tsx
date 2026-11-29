import * as React from 'react'
import * as TabsPrimitive from '@radix-ui/react-tabs'
import { motion } from 'framer-motion'
import { cn } from '@/lib/utils'

export const Tabs = TabsPrimitive.Root

// Scopes the sliding active-pill to one TabsList at a time: each TabsList mints its own id and
// hands it down, so unrelated tab bars on the same page (e.g. a group-stage selector nested
// inside the Overview/Fixtures/Standings bar) never try to slide a pill between each other.
const TabsGroupContext = React.createContext<string | undefined>(undefined)

export function TabsList({ className, ...props }: React.ComponentPropsWithoutRef<typeof TabsPrimitive.List>) {
  const groupId = React.useId()
  return (
    <TabsGroupContext.Provider value={groupId}>
      <TabsPrimitive.List
        className={cn(
          'inline-flex max-w-full items-center gap-1 rounded-full bg-white/10 p-1 overflow-x-auto no-scrollbar',
          className
        )}
        {...props}
      />
    </TabsGroupContext.Provider>
  )
}

export const TabsTrigger = React.forwardRef<
  React.ElementRef<typeof TabsPrimitive.Trigger>,
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.Trigger>
>(function TabsTrigger({ className, children, ...props }, forwardedRef) {
  const groupId = React.useContext(TabsGroupContext)
  const innerRef = React.useRef<HTMLButtonElement | null>(null)
  const [isActive, setIsActive] = React.useState(false)

  // Radix re-renders the trigger (updating its own data-state attribute) whenever the active tab
  // changes, so re-checking it here on every render keeps this in sync in both controlled
  // (value/onValueChange) and uncontrolled (defaultValue) usage without duplicating Tabs' state.
  React.useEffect(() => {
    setIsActive(innerRef.current?.getAttribute('data-state') === 'active')
  })

  return (
    <TabsPrimitive.Trigger
      ref={(node) => {
        innerRef.current = node
        if (typeof forwardedRef === 'function') forwardedRef(node)
        else if (forwardedRef) (forwardedRef as React.MutableRefObject<HTMLButtonElement | null>).current = node
      }}
      className={cn(
        'relative isolate whitespace-nowrap rounded-full px-3.5 py-2 text-sm font-semibold text-court-cream/55 transition-colors',
        'hover:text-court-cream/85',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500 focus-visible:ring-offset-2 focus-visible:ring-offset-ink',
        'data-[state=active]:text-cream-50',
        !groupId && 'data-[state=active]:bg-navy-900 data-[state=active]:shadow-sm',
        className
      )}
      {...props}
    >
      {isActive && groupId && (
        <motion.span
          layoutId={`${groupId}-pill`}
          className="absolute inset-0 -z-base rounded-full bg-navy-900 shadow-sm"
          transition={{ type: 'spring', stiffness: 420, damping: 34 }}
        />
      )}
      {children}
    </TabsPrimitive.Trigger>
  )
})

export function TabsContent({ className, ...props }: React.ComponentPropsWithoutRef<typeof TabsPrimitive.Content>) {
  return (
    <TabsPrimitive.Content
      className={cn(
        'mt-5 animate-fade-up focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ember-500 focus-visible:ring-offset-2 focus-visible:ring-offset-ink rounded-lg',
        className
      )}
      {...props}
    />
  )
}
