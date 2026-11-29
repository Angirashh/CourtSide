// Regenerates the PWA icon set in public/icons/ from the brand monogram in public/favicon.svg.
// Run with: node scripts/generate-pwa-icons.mjs
//
// INK and EMBER below mirror --color-ink / --color-ember-500 in src/index.css -- if the brand
// palette changes there, update these two constants and re-run this script.
import sharp from 'sharp'
import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const dirname = path.dirname(fileURLToPath(import.meta.url))
const outDir = path.join(dirname, '..', 'public', 'icons')

const INK = '#121212'
const EMBER = '#ff6538'

// "CS" monogram centered in a square. `scale` controls how much of the square the glyph
// occupies -- maskable icons need extra margin so platform masks (circle, squircle, ...) don't
// clip the letters.
function monogramSvg({ size, scale, rounded }) {
  const fontSize = Math.round(size * scale)
  const radius = rounded ? Math.round(size * 0.21) : 0
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
    <rect width="${size}" height="${size}" rx="${radius}" fill="${INK}"/>
    <text x="50%" y="54%" text-anchor="middle" dominant-baseline="middle"
      font-family="-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
      font-size="${fontSize}" font-weight="800" letter-spacing="-1" fill="${EMBER}">CS</text>
  </svg>`
}

const targets = [
  // Standard "any"-purpose icons keep favicon.svg's rounded-square look.
  { file: 'icon-192.png', size: 192, scale: 0.46, rounded: true },
  { file: 'icon-512.png', size: 512, scale: 0.46, rounded: true },
  // Maskable: flat square, no pre-rounding (the OS applies its own mask shape), glyph shrunk
  // to fit inside the ~80% safe zone so circular/squircle masks never clip it.
  { file: 'icon-512-maskable.png', size: 512, scale: 0.34, rounded: false },
  // Apple touch icon: iOS applies its own corner rounding, so this stays a flat square too.
  { file: 'apple-touch-icon-180.png', size: 180, scale: 0.46, rounded: false },
]

await mkdir(outDir, { recursive: true })

for (const target of targets) {
  const svg = monogramSvg(target)
  const png = await sharp(Buffer.from(svg)).png().toBuffer()
  await writeFile(path.join(outDir, target.file), png)
  console.log(`wrote ${target.file}`)
}
