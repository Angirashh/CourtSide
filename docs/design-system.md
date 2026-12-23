# Courtside design system

The source of truth for how Courtside looks and behaves. **Token values live in `frontend/src/index.css`** (the `@theme` block): this doc explains how to use them. The browsable version is the Courtside design system on claude.ai. When the two disagree, `index.css` wins for values and this doc wins for rules.

`npm run lint:design` (in `frontend/`) enforces the checkable rules. It runs in CI and after every Claude Code edit.

---

## 1. Principles

1. **Mobile first.** Courtside is used on phones, in sports halls, at arm's length, often on weak Wi-Fi. Design every screen at **390px wide** first, then scale up with `sm:` / `lg:`.
2. **One accent, used with intent.** `ember-500` marks the single most important action or label in a view. If two things on screen are ember, decide which matters more.
3. **Live is green, never orange.** `signal` means *happening right now* (Live, On court, live dots). Don't use it for decoration or success.
4. **Flat, bordered panels.** Surfaces are `bg-ink-card` on `bg-ink` with `border-white/10` and `shadow-md`. Depth comes from the surface step, not heavy shadows.
5. **Soft and rounded.** Buttons and badges are pills (`rounded-full`). Cards and dialogs are `rounded-2xl`. Only the VsBadge is near-square.
6. **Players first.** Show a player their next match, their standing and the next event before anything administrative. After a loss, point them at what's next.

## 2. Colour

The app is **dark-only** (`color-scheme: dark`).

| Role | Class | Value |
|---|---|---|
| Page background | `bg-ink` | #121212 |
| Surface (cards, dialogs, inputs, tables) | `bg-ink-card` | #292929 |
| Recessed strip | `bg-ink-deep` | #161616 |
| Primary text | `text-court-cream` | #f7f3eb |
| Secondary text | `text-court-cream/70` | |
| Muted text (**the floor**) | `text-court-cream/60` | 5.7:1 on cards |
| Accent | `bg-ember-500` / `text-ember-500` | #ff6538 |
| Accent hover | `ember-400` | #ff8660 |
| Accent pressed (never text) | `ember-600` | #e34f24 |
| Live | `text-signal` on `bg-signal/15` | #22c55e |
| Success | `text-success` on `bg-success-bg` | #4ade80 |
| Danger | `text-danger` on `bg-danger-bg` | #f0857a |
| Warning | `text-warning` on `bg-warning-bg` | #d9a53f |
| Hairline border | `border-white/10` | |
| Control border (inputs, outline buttons) | `border-white/35` | 3.1:1 |

Rules:
- **Never hard-code a colour** (`#…`, `rgb(…)`, `bg-[#…]`) or use raw Tailwind palette colours (`bg-amber-400`, `text-slate-300`). If a colour is missing, add a named token to `index.css` first.
- Text on `ember-500` is always `text-ink` (or `text-navy-950`), never white.
- Text contrast is ≥ 4.5:1 (≥ 3:1 at 24px+). Borders, icons and focus rings are ≥ 3:1. **No text below `/60` opacity.**
- Links use `text-ember-400` (passes on cards). Eyebrows use `text-ember-500`.
- Exceptions that must stay literal (Google sign-in colours, WebGL materials) carry a `design-allow: <reason>` comment.

## 3. Typography

One family: **Hanken Grotesk** (400–800), used for display, UI and labels (`font-mono` maps to it too).

| Style | Classes | Use |
|---|---|---|
| Display XL | `text-5xl font-extrabold` | landing hero |
| Display L | `text-4xl font-extrabold` | page heroes |
| H1 / H2 / H3 | `text-3xl` / `text-2xl` / `text-xl`, extrabold, leading 1.1 | headings (base styles in index.css) |
| Card title | `font-display text-lg` | CardTitle |
| Body | `text-base` | copy; inputs on mobile (prevents iOS zoom) |
| Body small | `text-sm` | default UI text |
| Caption | `text-xs font-semibold` | badges, meta (**preferred small size**) |
| Label XS | `text-[11px]` | dense rows only (**the minimum**) |
| Eyebrow | `font-mono text-[11px] uppercase tracking-[.2em] text-ember-500` | kicker above a heading |

- **No text below 11px.** Prefer 12px (`text-xs`) for chips and labels.
- **Numbers that change** (scores, ranks, standings, countdowns) use `tabular-nums` so they don't jitter.
- Sentence case for buttons and headings. Uppercase is only for eyebrows and tiny labels.

## 4. Spacing, size and shape

- 4px grid. The common steps are `gap-2` (8px), `gap-3`, `p-4` (16px gutters) and `p-5` (20px card padding).
- **Tap targets ≥ 44px**: `h-11` / `size-11` for every button, link-button, icon button and input. Primary CTAs are `h-12` (48px). Keep ≥ 8px (`gap-2`) between adjacent targets.
- If an icon must *look* small, keep the icon at `size-4`/`size-5` and pad the button out to 44px. Never shrink the hit area.
- Radius: `rounded-full` for buttons, badges and avatars · `rounded-2xl` for cards and dialogs · `rounded-lg` for inputs and registration badges · `rounded-[4px]` for the VsBadge only.
- Shadows: `shadow-sm` for controls, `shadow-md` for cards, `shadow-lg` for popovers and the sticky bar, `shadow-xl` for dialogs.

## 5. Components (reuse before you create)

Everything in `frontend/src/components/ui/` is the kit: Button, Badge, StatusBadge, RegistrationStatusBadge, Card (+ Header/Title/Description/Content/Footer), Input, PhoneInput, Label, FieldError, Select, Textarea, Switch, Tabs, Dialog, ConfirmDialog, Avatar, Skeleton, Spinner, EmptyState, InfoPill, VsBadge, Countdown, IconToggleGroup.

- **Look in `components/ui/` and the domain folders (`fixtures/`, `public/`, `tournament/`, `player/`) before writing a new component.** Extend a variant rather than forking a copy.
- **Button**: one `primary` (ember) per view. `outline` for secondary, `ghost` for tertiary, `danger` only to confirm destruction. Pass `loading` while a request is in flight.
- **Badge / StatusBadge**: use the existing status mappings (Upcoming, Live + pulse, On court + pulse, Completed, Registration open/closed). `pulse` is for live states only.
- **Dialog**: on mobile it's a bottom sheet. Keep the primary action at the bottom, within thumb reach.
- **New shared component?** Put it in `components/ui/`, give it variants instead of one-off props, and add it to this list.

## 6. States: every data view handles all of these

| State | Pattern |
|---|---|
| Loading | `Skeleton` shaped like the content (not a page-wide spinner) |
| Empty | `EmptyState` with an invitation, e.g. "Nothing live right now. Check back soon, or browse the archive below." |
| Error | An error state with a short reason and a 44px **Try again** button that refetches. Never fall through to the empty state or an endless skeleton. |
| Offline | Keep cached data visible, show the offline banner, and disable writes (score entry, registration) with a reason |
| Mutation failed | A sonner error toast. A failed score save must never look saved. |

"Nothing live right now" may only appear when the data loaded and really was empty.

## 7. Mobile patterns

- Primary navigation is the **bottom nav**. Put primary actions in the bottom third of the screen.
- Respect safe areas (`env(safe-area-inset-*)`) on every fixed bar and sheet.
- Use `svh` units (`min-h-svh`, `max-h-[92svh]`), not `vh`.
- Numeric fields use `inputMode="numeric"`. Phone numbers use PhoneInput.
- Hover is a bonus: every hover style also has `active:` feedback (Buttons use `active:scale-[0.98]`).
- Live data polls (TanStack Query `refetchInterval`) and refreshes on focus. Don't add pull-to-refresh.

## 8. Motion and layering

- Entrances use `animate-fade-up` (0.5s, `cubic-bezier(0.16,1,0.3,1)`) or `animate-scale-in` (0.2s). Micro-interactions use `duration-150`/`duration-200`. Exits mirror the entrance in reverse.
- Live tournament cards use `live-border`. Time-sensitive CTAs can use `animate-cta-glow`. Nothing loops except live indicators.
- **Everything stops under `prefers-reduced-motion`** (handled globally in index.css; don't add JS animations that bypass it).
- z-index: use the named scale from index.css. No `z-[…]` one-offs.

## 9. Brand assets and motifs

- Marks live in `frontend/public/images/brand/` (figure, wordmark, lockup) and `public/favicon.svg`. Use them on dark grounds only, and never recolour, stretch or re-typeset them.
- Motifs: the skewed **court lines** (`.court-line`), the figure watermark at 14% behind the wordmark, and the 3D court on the landing page.
- Icons: Lucide (`lucide-react`), `size-4` inside controls, inheriting `currentColor`.

## 10. Voice

Warm, sporty, brief. Talk to players as fellow players.
- Headlines: "Your game. Your people." · "Next on the radar"
- CTAs: "Claim your spot" · "Start tournament"
- Status words: Upcoming, Live, On court, Completed, Registration open, Opens soon.
- Errors say what happened and what to do next, without blame: "Couldn't load this right now. Check your connection and try again."

## 11. Changing the system

1. Change the value in `frontend/src/index.css` and the rule in this doc **in the same commit**.
2. Run `npm run lint:design`. If you fixed known debt, run `npm run lint:design -- --update-baseline` to shrink `scripts/design-baseline.json`.
3. Ask Claude to sync the claude.ai design system from the repo.

The baseline (`frontend/scripts/design-baseline.json`) lists violations that already existed when the check was added: legacy colours (`#100C0B`, `#ff5722`), medal and avatar palette colours, and `z-[…]` values. They're tolerated, but no file may gain more. Shrink it, never grow it.