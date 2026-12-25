// Turns the recording into docs/demo.gif and docs/social.png.
//   npm install playwright-core
//   node docs/source/render.mjs RECORDING.json            (needs Chrome and ffmpeg)
import { execFileSync } from "node:child_process"
import { mkdtempSync, readFileSync, rmSync } from "node:fs"
import { createRequire } from "node:module"
import { tmpdir } from "node:os"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"

const { chromium } = createRequire(join(process.cwd(), "x.js"))("playwright-core")
const here = dirname(fileURLToPath(import.meta.url)), docs = resolve(here, "..")
const runs = JSON.parse(readFileSync(process.argv[2], "utf8"))
const command = process.argv[3]
const FPS = 10, HOLD = 35
const [one, two] = [runs[0], runs[runs.length - 1]]
const text = rows => rows[rows.length - 1].map(s => s[0]).join("").trim()
const at = (run, n) => run.frames[Math.max(0, Math.min(n, run.frames.length - 1))]

// What the bar said in the middle of the second run, next to what came true.
const half = Math.round(two.took * FPS / 2)
const said = /([\d:]+ (?:s|min|to [\d:]+ s)) left/.exec(text(at(two, half)))
const verdict = said && `halfway it said ${said[1]} left, it took ${(two.took - half / FPS).toFixed(1)} s`

const browser = await chromium.launch({ channel: "chrome" })
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } })
await page.goto(pathToFileURL(join(here, "page.html")).href)
await page.evaluate(() => Promise.all([...document.fonts].map(f => f.load())))
const canvas = page.locator("canvas")

const last = Math.ceil(Math.max(one.took, two.took) * FPS) + HOLD
const start = Math.round(two.took * FPS * .62)            // the first picture shows the middle
const folder = mkdtempSync(join(tmpdir(), "thereyet-demo-"))
for (let i = 0; i <= last; i++) {
  const n = (start + i) % (last + 1)
  await page.evaluate(x => demo(x), {
    first: at(one, n), second: at(two, n),
    titles: [["First run", "it learns"], ["Second run", "it knows"]],
    verdict: n > two.took * FPS + 2 ? verdict : null,
  })
  await canvas.screenshot({ path: join(folder, String(i).padStart(4, "0") + ".png") })
}
execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-framerate", String(FPS), "-i", join(folder, "%04d.png"),
  "-vf", "split[a][b];[a]palettegen=max_colors=48:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
  join(docs, "demo.gif")])
await page.evaluate(x => social(x), { command, bar: shorter(at(two, start).at(-1)) })
await canvas.screenshot({ path: join(docs, "social.png") })
await browser.close()
rmSync(folder, { recursive: true })
console.log(verdict, "|", last + 1, "pictures")

// The same bar for a narrower window: takes out part of the line, in the same proportion.
function shorter(spans) {
  const line = s => /^[\u2501\u2578]+$/.test(s[0].trim()) && s[0].trim().length > 1
  const length = spans.filter(line).reduce((n, s) => n + s[0].length, 0)
  const total = spans.reduce((n, s) => n + s[0].trimEnd().length, 0)
  const keep = (length - Math.max(0, total - 60)) / length
  return spans.map(s => line(s) ? ["\u2501".repeat(Math.round(s[0].length * keep)), ...s.slice(1)] : s)
}
