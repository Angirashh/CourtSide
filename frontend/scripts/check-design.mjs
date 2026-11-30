#!/usr/bin/env node
/**
 * Courtside design-system check.
 *
 * Scans frontend/src for things the design system forbids (see docs/design-system.md):
 * hard-coded colours, tiny text, text fainter than court-cream/60, sub-44px tap targets,
 * one-off z-index values, ember-600 used as text, and raw Tailwind palette colours.
 *
 * Usage (from frontend/):
 *   node scripts/check-design.mjs                 check all of src/
 *   node scripts/check-design.mjs a.tsx b.tsx     check only these files
 *   node scripts/check-design.mjs --hook          Claude Code PostToolUse hook (reads the edited file from stdin)
 *   node scripts/check-design.mjs --update-baseline   accept everything currently in src/ as known debt
 *
 * Known existing violations live in scripts/design-baseline.json. They are tolerated, but a file may
 * never gain MORE of them. Fix one and the script tells you to shrink the baseline.
 * Escape hatch for a deliberate exception: put `design-allow: <reason>` in a comment on the same line.
 */
import { readFileSync, writeFileSync, readdirSync, statSync, existsSync } from 'node:fs'
import { join, relative, resolve, dirname, extname } from 'node:path'
import { fileURLToPath } from 'node:url'

const FRONTEND = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const SRC = join(FRONTEND, 'src')
const BASELINE = join(FRONTEND, 'scripts', 'design-baseline.json')
const EXTS = new Set(['.tsx', '.ts', '.jsx', '.js', '.css'])

const PALETTE = 'red|blue|green|gray|slate|zinc|neutral|stone|orange|amber|yellow|lime|emerald|teal|cyan|sky|indigo|violet|purple|fuchsia|pink|rose'

/** Each rule: id, message, regex (global), optional test(match, line) → true when it is a violation. */
const RULES = [
  {
    id: 'hex-color',
    msg: 'Hard-coded colour. Use a token from index.css (ink, ink-card, court-cream, ember-500, signal, danger…).',
    re: /#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?\b|#[0-9a-fA-F]{3}\b(?![0-9a-zA-Z-])/g,
    skipFile: (f) => f.endsWith('index.css'), // tokens are defined there
    test: (m, line) => {
      if (/^\s*(\/\/|\*|\/\*)/.test(line)) return false // comments
      const i = line.indexOf(m)
      if (/[-_g-zG-Z]/.test(line[i + m.length] ?? '')) return false // an anchor/id like "#add-player", not a colour
      return !/href=["'{]?$|url\($/.test(line.slice(Math.max(0, i - 7), i))
    },
  },
  {
    id: 'raw-palette',
    msg: 'Raw Tailwind palette colour. Use a Courtside token (success, warning, danger, signal, ember-*, navy-*…).',
    re: new RegExp(String.raw`\b(?:[a-z-]+:)*(?:text|bg|border|ring|fill|stroke|from|to|via|outline|decoration|shadow)-(?:${PALETTE})-\d{2,3}\b`, 'g'),
  },
  {
    id: 'tiny-text',
    msg: 'Text below 11px. The minimum is 11px (text-[11px]); prefer text-xs (12px) for labels and chips.',
    re: /\btext-\[(\d+(?:\.\d+)?)(px|rem)\]/g,
    test: (m) => {
      const [, n, unit] = m.match(/\[(\d+(?:\.\d+)?)(px|rem)\]/)
      return (unit === 'rem' ? Number(n) * 16 : Number(n)) < 11
    },
  },
  {
    id: 'faint-text',
    msg: 'Text fainter than court-cream/60 fails contrast (4.5:1). Use /60 or stronger (text-muted).',
    re: /\b(?:[a-z-]+:)*text-(?:court-cream|cream-\d+|white)\/(\d+)\b/g,
    test: (m) => Number(m.split('/').pop()) < 60,
  },
  {
    id: 'ember-600-text',
    msg: 'ember-600 text is 3.75:1 on cards. Use text-ember-500 (labels) or text-ember-400 (links).',
    re: /\b(?:[a-z-]+:)*text-ember-600\b/g,
  },
  {
    id: 'small-tap-target',
    msg: 'Tappable element under 44px. Use h-11 / size-11 (44px) or pad the hit area out to 44px.',
    re: /\b(?:[a-z]+:)?(?:size|h)-(?:[5-9]|10)\b/g,
    // Only on lines that are clearly an interactive element (heuristic; multi-line JSX can slip through).
    test: (_m, line) => /<button\b|<Button\b|<Link\b|<a\s|onClick=|role="button"|size="icon"/.test(line),
  },
  {
    id: 'arbitrary-z',
    msg: 'One-off z-index. Use the named z-index scale from index.css.',
    re: /\bz-\[[^\]]+\]/g,
  },
]

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    const s = statSync(p)
    if (s.isDirectory()) walk(p, out)
    else if (EXTS.has(extname(p))) out.push(p)
  }
  return out
}

function scan(file) {
  const rel = relative(FRONTEND, file).split('\\').join('/')
  const text = readFileSync(file, 'utf8')
  const found = []
  text.split('\n').forEach((line, i) => {
    if (line.includes('design-allow')) return
    for (const rule of RULES) {
      if (rule.skipFile?.(rel)) continue
      for (const m of line.matchAll(rule.re)) {
        if (rule.test && !rule.test(m[0], line)) continue
        found.push({ file: rel, line: i + 1, rule: rule.id, match: m[0], msg: rule.msg })
      }
    }
  })
  return found
}

const key = (v) => `${v.file}|${v.rule}|${v.match}`
function tally(violations) {
  const t = {}
  for (const v of violations) t[key(v)] = (t[key(v)] ?? 0) + 1
  return t
}

// ---- args ----
const args = process.argv.slice(2)
const hook = args.includes('--hook')
const update = args.includes('--update-baseline')
let files = args.filter((a) => !a.startsWith('--')).map((f) => resolve(f))

if (hook) {
  // Claude Code passes the tool call as JSON on stdin.
  let input = {}
  try { input = JSON.parse(readFileSync(0, 'utf8') || '{}') } catch { process.exit(0) }
  const p = input?.tool_input?.file_path
  if (!p || !resolve(p).startsWith(SRC + '/') || !EXTS.has(extname(p)) || !existsSync(p)) process.exit(0)
  files = [resolve(p)]
}
if (!files.length) files = walk(SRC)
files = files.filter((f) => f.startsWith(SRC) && existsSync(f))

const violations = files.flatMap(scan)

if (update) {
  const all = walk(SRC).flatMap(scan)
  writeFileSync(BASELINE, JSON.stringify(tally(all), Object.keys(tally(all)).sort(), 2) + '\n')
  console.log(`Baseline written: ${all.length} known violation(s) in scripts/design-baseline.json`)
  process.exit(0)
}

const baseline = existsSync(BASELINE) ? JSON.parse(readFileSync(BASELINE, 'utf8')) : {}
const current = tally(violations)
const scannedFiles = new Set(files.map((f) => relative(FRONTEND, f).split('\\').join('/')))

// New = more occurrences of a file|rule|match than the baseline allows.
const allowance = { ...baseline }
const fresh = []
for (const v of violations) {
  const k = key(v)
  if (allowance[k] > 0) allowance[k]--
  else fresh.push(v)
}
const fixed = Object.entries(baseline).filter(([k, n]) => scannedFiles.has(k.split('|')[0]) && (current[k] ?? 0) < n)

if (fresh.length) {
  const out = hook ? console.error : console.log
  out(`\nCourtside design check: ${fresh.length} new violation(s). See docs/design-system.md.\n`)
  for (const v of fresh) out(`  ${v.file}:${v.line}  [${v.rule}]  ${v.match}\n      → ${v.msg}`)
  out('\nFix them, or for a deliberate exception add a `design-allow: <reason>` comment on that line.\n')
  process.exit(hook ? 2 : 1) // exit 2 = Claude Code shows this to Claude so it fixes it
}
if (fixed.length && !hook) {
  console.log(`Nice: ${fixed.length} baseline item(s) are fixed. Run \`npm run lint:design -- --update-baseline\` to lock that in.`)
}
if (!hook) console.log(`Courtside design check passed (${files.length} files, ${violations.length - fresh.length} known baseline item(s)).`)
