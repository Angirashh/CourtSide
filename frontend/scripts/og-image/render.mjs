// Renders scripts/og-image/og-image.svg to public/og-image.png (the 1200x630 link-preview card).
// Run from frontend/: node scripts/og-image/render.mjs
//
// Why the font dance: sharp rasterises SVG with librsvg, which only sees fonts that fontconfig
// knows about. Hanken Grotesk isn't installed system-wide on most machines (or in CI), so we point
// fontconfig at the @fontsource copy already in node_modules. That package only ships WOFF/WOFF2,
// which sharp's bundled fontconfig silently ignores (you get Helvetica instead), so we unpack the
// WOFF files to plain TTF first. On macOS pango defaults to its CoreText backend, which ignores
// fontconfig entirely, so PANGOCAIRO_BACKEND=fc forces the fontconfig path on every platform.
// Both env vars have to be set before sharp (and its libvips/pango) is first loaded, hence the
// dynamic import below.
//
// Why the wordmark is inlined: the SVG references the official wordmark lockup by relative path
// so it previews in a browser, but librsvg can't resolve relative paths from an in-memory buffer,
// so we swap that href for a data: URI.
import { mkdtemp, readFile, writeFile, stat } from 'node:fs/promises'
import { inflateSync } from 'node:zlib'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const dirname = path.dirname(fileURLToPath(import.meta.url))
const frontendDir = path.join(dirname, '..', '..')
const srcSvg = path.join(dirname, 'og-image.svg')
const outPng = path.join(frontendDir, 'public', 'og-image.png')
const wordmarkHref = '../../public/images/brand/courtside-wordmark.svg'
const MAX_BYTES = 300 * 1024

// WOFF 1.0 -> TTF: a WOFF file is an sfnt whose tables are individually zlib-compressed (a table
// is stored raw when compressing didn't help). Rebuild the sfnt header and directory around the
// inflated tables. Spec: https://www.w3.org/TR/WOFF/
function woffToTtf(woff) {
  if (woff.toString('latin1', 0, 4) !== 'wOFF') throw new Error('not a WOFF 1.0 file')
  const flavor = woff.readUInt32BE(4)
  const numTables = woff.readUInt16BE(12)
  const tables = []
  for (let i = 0; i < numTables; i++) {
    const e = 44 + i * 20
    const offset = woff.readUInt32BE(e + 4)
    const compLength = woff.readUInt32BE(e + 8)
    const origLength = woff.readUInt32BE(e + 12)
    const raw = woff.subarray(offset, offset + compLength)
    tables.push({
      tag: woff.subarray(e, e + 4),
      checksum: woff.readUInt32BE(e + 16),
      data: compLength < origLength ? inflateSync(raw) : raw,
    })
  }
  const entrySelector = Math.floor(Math.log2(numTables))
  const searchRange = 2 ** entrySelector * 16
  const header = Buffer.alloc(12 + numTables * 16)
  header.writeUInt32BE(flavor, 0)
  header.writeUInt16BE(numTables, 4)
  header.writeUInt16BE(searchRange, 6)
  header.writeUInt16BE(entrySelector, 8)
  header.writeUInt16BE(numTables * 16 - searchRange, 10)
  const chunks = [header]
  let offset = header.length
  tables.forEach((t, i) => {
    const e = 12 + i * 16
    t.tag.copy(header, e)
    header.writeUInt32BE(t.checksum, e + 4)
    header.writeUInt32BE(offset, e + 8)
    header.writeUInt32BE(t.data.length, e + 12)
    const padded = Buffer.alloc((t.data.length + 3) & ~3)
    t.data.copy(padded)
    chunks.push(padded)
    offset += padded.length
  })
  return Buffer.concat(chunks)
}

// Font setup: unpack the latin weights we use into a private dir and write a minimal fonts.conf.
const fontSrcDir = path.join(frontendDir, 'node_modules', '@fontsource', 'hanken-grotesk', 'files')
const fontDir = await mkdtemp(path.join(tmpdir(), 'og-fonts-'))
for (const weight of [400, 500, 600, 700, 800]) {
  const file = `hanken-grotesk-latin-${weight}-normal`
  const woff = await readFile(path.join(fontSrcDir, `${file}.woff`))
  await writeFile(path.join(fontDir, `${file}.ttf`), woffToTtf(woff))
}
const confPath = path.join(fontDir, 'fonts.conf')
await writeFile(
  confPath,
  `<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <dir>${fontDir}</dir>
  <cachedir>${path.join(fontDir, 'cache')}</cachedir>
</fontconfig>
`,
)
process.env.FONTCONFIG_FILE = confPath
process.env.PANGOCAIRO_BACKEND = 'fc'

const { default: sharp } = await import('sharp')

let svg = await readFile(srcSvg, 'utf8')
if (!svg.includes(wordmarkHref)) throw new Error(`og-image.svg no longer references ${wordmarkHref}`)
const wordmark = await readFile(path.join(frontendDir, 'public', 'images', 'brand', 'courtside-wordmark.svg'))
svg = svg.replace(wordmarkHref, `data:image/svg+xml;base64,${wordmark.toString('base64')}`)

await sharp(Buffer.from(svg))
  .resize(1200, 630)
  .png({ compressionLevel: 9 })
  .toFile(outPng)

const { size } = await stat(outPng)
console.log(`wrote public/og-image.png (${(size / 1024).toFixed(1)} KB)`)
if (size > MAX_BYTES) {
  console.error(`og-image.png is over ${MAX_BYTES / 1024} KB; WhatsApp may skip it`)
  process.exit(1)
}
