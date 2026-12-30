const LAST_UPDATED = 'December 30, 2026'
const CONTACT_EMAIL = 'courtsidesport.admin@gmail.com'

export function PrivacyPolicyPage() {
  return (
    <div className="mx-auto max-w-2xl space-y-10 pb-10">
      <header>
        <p className="mb-1 font-mono text-[11px] uppercase tracking-[.2em] text-ember-500">Legal</p>
        <h1 className="font-display text-3xl leading-tight tracking-tight text-court-cream sm:text-4xl">
          Privacy policy
        </h1>
        <p className="mt-3 font-sans text-sm text-court-cream/60">Last updated {LAST_UPDATED}</p>
      </header>

      <Section title="The short version">
        <p>
          Courtside runs racquet-sport tournaments — schedules, live scores, standings and player profiles. We
          collect what we need to run those features and nothing more: we don&apos;t sell your data, and we don&apos;t
          use it for advertising.
        </p>
      </Section>

      <Section title="What we collect">
        <List
          items={[
            <>
              <strong className="text-court-cream">If you sign in with Google</strong> — your name, email address
              and profile photo, via Google&apos;s own sign-in. We never see or store your Google password.
            </>,
            <>
              <strong className="text-court-cream">If you organise or run a tournament as staff</strong> — your
              login details, and for court-side operators, a PIN (stored as a salted hash, never in plain text).
            </>,
            <>
              <strong className="text-court-cream">If you&apos;re on a tournament roster</strong> — whatever name
              and contact details the organiser enters for you. Organisers can add players to a roster directly, so
              this can happen even before you&apos;ve created a Courtside account yourself.
            </>,
            <>
              <strong className="text-court-cream">Match and tournament activity</strong> — scores, results,
              schedules, and the lifetime stats (points, win/loss record) attached to your athlete profile.
            </>,
            <>
              <strong className="text-court-cream">Standard technical data</strong> — things like IP address and
              browser type, collected automatically by our hosting infrastructure for security and debugging, the
              same as almost any website.
            </>,
          ]}
        />
      </Section>

      <Section title="What's public">
        <p>
          Athlete profiles, tournament brackets, standings and live match scores are <strong className="text-court-cream">public
          by design</strong> — that&apos;s the point of a spectator-facing tournament platform. Anyone with the link
          can view them without signing in. If you register to play, your match results and career stats will be
          visible to the public under your profile.
        </p>
      </Section>

      <Section title="How we use it">
        <List
          items={[
            'To run the tournament features you use: scheduling, scoring, standings and live updates.',
            'To build and show your public athlete profile and career stats.',
            'To let organisers manage their own events and rosters.',
            'To find and fix bugs — if error tracking is enabled, we see technical crash reports, not your tournament data.',
          ]}
        />
      </Section>

      <Section title="Who we share it with">
        <List
          items={[
            <>Google — only to verify your sign-in. We don&apos;t share your Courtside activity with Google.</>,
            <>
              Our error-tracking and cloud-hosting providers — to keep the app running and fix crashes. They see
              technical data needed to operate the service, not a feed of your personal activity.
            </>,
            <>We do not sell your data, to anyone, ever.</>,
          ]}
        />
      </Section>

      <Section title="Junior tournaments">
        <p>
          Roster entries for junior (under-18) players are added by tournament organisers or guardians, not
          self-registered by minors on their own. If you&apos;re a parent or guardian and want a junior
          player&apos;s roster entry corrected or removed, contact us using the email below.
        </p>
      </Section>

      <Section title="How long we keep it">
        <p>
          We keep account and tournament history for as long as your account exists, so your career stats and
          match history stay available to you. You can ask us to delete your account and data at any time.
        </p>
      </Section>

      <Section title="Your rights">
        <p>
          You can ask us to show you what data we hold about you, correct it, or delete it. Email{' '}
          <a href={`mailto:${CONTACT_EMAIL}`} className="text-ember-500 underline underline-offset-2">
            {CONTACT_EMAIL}
          </a>{' '}
          and we&apos;ll handle your request.
        </p>
      </Section>

      <Section title="Changes to this policy">
        <p>
          If this policy changes, we&apos;ll update the date at the top of this page. Significant changes will be
          communicated through the app where practical.
        </p>
      </Section>

      <Section title="Contact us">
        <p>
          Questions about this policy or your data?{' '}
          <a href={`mailto:${CONTACT_EMAIL}`} className="text-ember-500 underline underline-offset-2">
            {CONTACT_EMAIL}
          </a>
        </p>
      </Section>
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="font-display text-xl leading-tight tracking-tight text-court-cream">{title}</h2>
      <div className="mt-3 space-y-3 font-sans text-sm leading-relaxed text-court-cream/80">{children}</div>
    </section>
  )
}

function List({ items }: { items: React.ReactNode[] }) {
  return (
    <ul className="list-disc space-y-2 pl-5 marker:text-ember-500">
      {items.map((item, i) => (
        <li key={i}>{item}</li>
      ))}
    </ul>
  )
}
