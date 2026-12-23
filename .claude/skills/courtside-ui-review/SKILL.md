---
name: courtside-ui-review
description: Review UI changes in the Courtside frontend against the Courtside design system and mobile rules before finishing. Use after building or changing any screen or component, or when asked to review, audit or check UI in this repo.
---

# Courtside UI review

Review the current UI change against `docs/design-system.md`. Be specific and fix what you find. Don't just list it.

## 1. Scope
- Find what changed: `git diff --name-only main...HEAD -- frontend/src` plus uncommitted changes. If the user named a screen or component, review that instead.
- Read `docs/design-system.md` and each changed file in full.

## 2. Automated checks (in `frontend/`)
- `npm run lint:design`: fix every new violation.
- `npm run lint` and `npm run build`: must pass.

## 3. Manual checklist (what the script can't see)
For each changed screen or component, check:

**Tokens and style**
- [ ] Only tokens from index.css. No new colours, fonts, radii or shadows, and no style borrowed from a generic design skill.
- [ ] At most one `ember-500` primary action in the view. `signal` is used only for live states.
- [ ] It reuses `components/ui/` (Button, Badge, Card, Dialog, EmptyState, Skeleton…) rather than hand-rolled copies.

**Mobile (390px)**
- [ ] Every tappable thing is ≥ 44px, including multi-line JSX the script misses, plus `Link`s and custom `div onClick`s. Keep ≥ 8px between targets.
- [ ] Primary actions are within thumb reach (bottom third, or the sheet footer).
- [ ] No horizontal overflow at 360–390px. Long names truncate rather than wrap the layout.
- [ ] Fixed bars and sheets respect safe areas, and heights use `svh`.
- [ ] Numeric inputs use `inputMode="numeric"`. Text inputs are 16px on mobile.

**States**
- [ ] Loading → Skeleton shaped like the content.
- [ ] Empty → EmptyState with an inviting line.
- [ ] Error → a reason plus a "Try again" that refetches. It never falls through to the empty state.
- [ ] Offline → cached data visible, writes disabled with a reason.
- [ ] Failed mutation → an error toast, with no false success.

**Content and accessibility**
- [ ] Text ≥ 11px and contrast ≥ 4.5:1 (no text below `/60`).
- [ ] Scores, ranks and countdowns use `tabular-nums`.
- [ ] Icon-only buttons have an `aria-label`. Focus rings are visible.
- [ ] Copy is warm, brief and sentence case. Status words match section 10.
- [ ] Animations respect `prefers-reduced-motion`.

## 4. Look at it
If a dev server and browser automation are available, screenshot the changed screens at 390×844 (and at 1280 wide if they're desktop-relevant) and check them against the checklist. Fix, then re-check once.

## 5. Report
End with a short list: what you fixed, anything you deliberately left (with the reason), and any rule in `docs/design-system.md` that seems wrong or missing, so the user can update the system.
