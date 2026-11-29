import { Children, cloneElement, isValidElement, useEffect, useId, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { Clock3, KeyRound, Mail, ShieldCheck, Users } from 'lucide-react'
import { motion, AnimatePresence } from 'framer-motion'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { FieldError, Input, Label, PhoneInput } from '@/components/ui/input'
import { BrandWatermark, BrandWordmark } from '@/components/brand/logo'
import { BrandIntro, useShouldPlayIntro } from '@/components/brand/brand-intro'
import { FullPageBrandLoader } from '@/components/brand/brand-loader'
import { useOrganiserLogin, useOrganiserSignup, useOperatorLogin } from '@/hooks/use-auth'
import { extractErrorMessage } from '@/lib/api/client'
import { cn } from '@/lib/utils'

type Role = 'ORGANISER' | 'OPERATOR'

export function AuthPage() {
  // A "Join as operator" link elsewhere in the app can deep-link straight into the
  // operator tab (e.g. `/login?role=operator`) instead of dropping people on Organiser
  // and making them find the toggle themselves.
  const [searchParams] = useSearchParams()
  const [role, setRole] = useState<Role>(searchParams.get('role')?.toUpperCase() === 'OPERATOR' ? 'OPERATOR' : 'ORGANISER')
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const shouldPlayIntro = useShouldPlayIntro()
  const [introDone, setIntroDone] = useState(false)
  // Set the instant a login mutation succeeds, holding the role-home path to redirect to --
  // swaps the whole card for a full-page loader for one render before navigating away, rather
  // than letting the form flash back into view underneath the route change.
  const navigate = useNavigate()
  const [signingInTo, setSigningInTo] = useState<string | null>(null)

  useEffect(() => {
    if (signingInTo) navigate(signingInTo)
  }, [signingInTo, navigate])

  return (
    <div className="relative flex min-h-svh items-center justify-center overflow-hidden bg-atmosphere px-4 py-10">
      {shouldPlayIntro && !introDone && <BrandIntro onDone={() => setIntroDone(true)} />}
      <div className="pointer-events-none absolute inset-0 opacity-[0.04] [background-image:radial-gradient(circle,white_1px,transparent_1px)] [background-size:22px_22px]" />

      {signingInTo ? (
        <FullPageBrandLoader label="Signing you in…" />
      ) : (
        <div className="relative w-full max-w-md animate-fade-up">
          <div className="relative mb-8 flex flex-col items-center text-center">
            <BrandWatermark size={150} className="left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2" />
            <BrandWordmark size={40} />
            <p className="mt-1 text-sm text-cream-200/70">Every route tells a story. Run yours, swiftly.</p>
          </div>

          <div className="rounded-2xl border border-white/10 bg-white/[0.04] p-1.5 shadow-2xl shadow-navy-950/40 backdrop-blur-sm">
            <div className="grid grid-cols-2 gap-1 rounded-full bg-navy-950/40 p-1">
              <RoleTab active={role === 'ORGANISER'} onClick={() => setRole('ORGANISER')} icon={ShieldCheck} label="Organiser" />
              <RoleTab active={role === 'OPERATOR'} onClick={() => setRole('OPERATOR')} icon={Users} label="Court Operator" />
            </div>

            <div className="p-5 pt-4">
              <AnimatePresence mode="wait">
                {role === 'ORGANISER' ? (
                  <motion.div key="organiser" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.18 }}>
                    <div className="mb-4 flex justify-center gap-1 rounded-full bg-navy-950/30 p-1 text-xs font-semibold">
                      <button
                        onClick={() => setMode('login')}
                        className={cn('flex-1 rounded-full py-1.5 transition-colors', mode === 'login' ? 'bg-ink text-court-cream' : 'text-cream-200/70')}
                      >
                        Log in
                      </button>
                      <button
                        onClick={() => setMode('signup')}
                        className={cn('flex-1 rounded-full py-1.5 transition-colors', mode === 'signup' ? 'bg-ink text-court-cream' : 'text-cream-200/70')}
                      >
                        Create account
                      </button>
                    </div>
                    {mode === 'login' ? (
                      <OrganiserLoginForm onSignedIn={() => setSigningInTo('/organiser')} />
                    ) : (
                      <OrganiserSignupForm onDone={() => setMode('login')} />
                    )}
                  </motion.div>
                ) : (
                  <motion.div key="operator" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.18 }}>
                    <OperatorLoginForm onSignedIn={() => setSigningInTo('/operator')} />
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function RoleTab({ active, onClick, icon: Icon, label }: { active: boolean; onClick: () => void; icon: typeof ShieldCheck; label: string }) {
  return (
    <button
      onClick={onClick}
      className={cn(
        'flex items-center justify-center gap-1.5 rounded-full py-2.5 text-xs font-bold transition-[background-color,color,box-shadow]',
        active ? 'bg-ember-500 text-ink shadow-sm' : 'text-cream-200/50 hover:text-cream-100'
      )}
    >
      <Icon className="size-3.5" aria-hidden="true" />
      {label}
    </button>
  )
}

const organiserLoginSchema = z.object({
  identifier: z.string().min(3, 'Enter your email or phone'),
  pin: z.string().min(4, 'PIN must be at least 4 characters'),
})

function OrganiserLoginForm({ onSignedIn }: { onSignedIn: () => void }) {
  const login = useOrganiserLogin()
  const { register, handleSubmit, formState: { errors } } = useForm<z.infer<typeof organiserLoginSchema>>({
    resolver: zodResolver(organiserLoginSchema),
  })

  const onSubmit = handleSubmit((values) => {
    login.mutate(values, {
      onSuccess: onSignedIn,
      onError: (err) => toast.error(extractErrorMessage(err)),
    })
  })

  return (
    <form onSubmit={onSubmit} className="space-y-3.5">
      <FormField label="Email or phone" icon={Mail}>
        <Input autoComplete="username" placeholder="you@club.com" {...register('identifier')} />
        <FieldError>{errors.identifier?.message}</FieldError>
      </FormField>
      <FormField label="PIN" icon={KeyRound}>
        <Input type="password" autoComplete="current-password" placeholder="••••••" {...register('pin')} />
        <FieldError>{errors.pin?.message}</FieldError>
      </FormField>
      <Button type="submit" className="w-full" size="lg" loading={login.isPending}>
        Log in
      </Button>
    </form>
  )
}

const organiserSignupSchema = z
  .object({
    name: z.string().min(2, 'Enter your name'),
    email: z.string().email('Enter a valid email').optional().or(z.literal('')),
    phone: z.string().regex(/^[6-9]\d{9}$/, 'Enter a valid 10-digit mobile number').optional().or(z.literal('')),
    pin: z.string().min(4, 'At least 4 characters'),
  })
  .refine((data) => data.email || data.phone, { message: 'Add an email or phone number', path: ['email'] })

function OrganiserSignupForm({ onDone }: { onDone: () => void }) {
  const [pending, setPending] = useState(false)
  const signup = useOrganiserSignup()
  const { register, handleSubmit, formState: { errors } } = useForm<z.infer<typeof organiserSignupSchema>>({
    resolver: zodResolver(organiserSignupSchema),
  })

  const onSubmit = handleSubmit((values) => {
    signup.mutate(
      { name: values.name, email: values.email || undefined, phone: values.phone || undefined, pin: values.pin },
      {
        // No token comes back — the account is pending until a superadmin approves it — so
        // show a confirmation state instead of navigating in.
        onSuccess: () => setPending(true),
        onError: (err) => toast.error(extractErrorMessage(err)),
      }
    )
  })

  if (pending) {
    return (
      <div className="flex flex-col items-center gap-3 py-4 text-center">
        <div className="flex size-12 items-center justify-center rounded-full bg-ember-100 text-ember-500">
          <Clock3 className="size-6" />
        </div>
        <div>
          <p className="font-display text-lg text-cream-50">Request sent</p>
          <p className="mt-1 text-sm text-cream-200/70">
            Your account is pending approval from the tournament admin. You’ll be able to log in once it’s approved.
          </p>
        </div>
        <Button variant="outline" className="mt-1 border-white/20 text-cream-100 hover:bg-white/10" onClick={onDone}>
          Back to log in
        </Button>
      </div>
    )
  }

  return (
    <form onSubmit={onSubmit} className="space-y-3.5">
      <FormField label="Full name">
        <Input autoComplete="name" placeholder="Rhythm Mahajan" {...register('name')} />
        <FieldError>{errors.name?.message}</FieldError>
      </FormField>
      <FormField label="Email">
        <Input type="email" autoComplete="email" placeholder="you@club.com" {...register('email')} />
        <FieldError>{errors.email?.message}</FieldError>
      </FormField>
      <FormField label="Phone (optional)">
        <PhoneInput {...register('phone')} />
        <FieldError>{errors.phone?.message}</FieldError>
      </FormField>
      <FormField label="Choose a PIN">
        <Input type="password" autoComplete="new-password" placeholder="At least 4 characters" {...register('pin')} />
        <FieldError>{errors.pin?.message}</FieldError>
      </FormField>
      <Button type="submit" className="w-full" size="lg" loading={signup.isPending}>
        Create organiser account
      </Button>
    </form>
  )
}

const operatorLoginSchema = z.object({
  identifier: z.string().min(3, 'Enter your email or phone'),
  tournament_id: z.string().min(3, 'Ask your organiser for the Tournament ID'),
  // PIN field disabled while backend PIN verification is off (see routes_auth.operator_login).
  // pin: z.string().min(4, 'Enter the invite code'),
})

function OperatorLoginForm({ onSignedIn }: { onSignedIn: () => void }) {
  const login = useOperatorLogin()
  const { register, handleSubmit, formState: { errors } } = useForm<z.infer<typeof operatorLoginSchema>>({
    resolver: zodResolver(operatorLoginSchema),
  })

  const onSubmit = handleSubmit((values) => {
    login.mutate(values, {
      onSuccess: onSignedIn,
      onError: (err) => toast.error(extractErrorMessage(err)),
    })
  })

  return (
    <form onSubmit={onSubmit} className="space-y-3.5">
      <p className="rounded-lg bg-navy-950/30 px-3 py-2.5 text-xs text-cream-200/70">
        Your organiser invited you to this tournament. Enter the email or phone you were invited with, plus the
        Tournament ID, to start scoring matches.
      </p>
      <FormField label="Email or phone">
        <Input autoComplete="username" placeholder="you@example.com" {...register('identifier')} />
        <FieldError>{errors.identifier?.message}</FieldError>
      </FormField>
      <FormField label="Tournament ID">
        <Input placeholder="TOURN_xxxxxxxx" {...register('tournament_id')} />
        <FieldError>{errors.tournament_id?.message}</FieldError>
      </FormField>
      {/* Invite PIN field disabled while backend PIN verification is off (see routes_auth.operator_login).
      <FormField label="Invite PIN">
        <Input type="password" placeholder="••••••" {...register('pin')} />
        <FieldError>{errors.pin?.message}</FieldError>
      </FormField>
      */}
      <Button type="submit" className="w-full" size="lg" loading={login.isPending}>
        Log in to score matches
      </Button>
    </form>
  )
}

function FormField({ label, icon: Icon, children }: { label: string; icon?: typeof Mail; children: React.ReactNode }) {
  const id = useId()
  // The control is always the first child (an Input/PhoneInput); FieldError, if present,
  // follows it -- cloning in the id here is what lets Label stay a plain <Label>children
  // API at every call site instead of each one wiring its own id/htmlFor by hand.
  const [control, ...rest] = Children.toArray(children)
  const controlWithId = isValidElement(control) ? cloneElement(control, { id } as Record<string, unknown>) : control

  return (
    <div className="space-y-1.5">
      <Label htmlFor={id} className="flex items-center gap-1.5 text-cream-100/80">
        {Icon && <Icon className="size-3.5" aria-hidden="true" />}
        {label}
      </Label>
      {controlWithId}
      {rest}
    </div>
  )
}
