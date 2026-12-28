// Turns the recording into docs/demo.gif and docs/social.png.
//   npm install playwright-core
//   node docs/source/render.mjs RECORDING.json "yet pytest -v"      (needs Chrome and ffmpeg)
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
const SPEED = 3                                          // the pictures say so
const [one, two] = [runs[0], runs[runs.length - 1]]
const text = rows => rows[rows.length - 1].map(s => s[0]).join("").trim()
const at = (run, n) => run.frames[Math.max(0, Math.min(n, run.frames.length - 1))]

// Halfway through the time of the second run: the percentage of the tool itself, and ours.
const half = Math.round(two.took * FPS / 2)
const own = at(two, half).slice(0, -1).flatMap(r => [...r.map(s => s[0]).join("").matchAll(/(\d+)%/g)]).pop()
const ours = /(\d+)%/.exec(text(at(two, half)))
const verdict = own && ours && `at half time ${command.split(" ")[1]} said ${own[1]}%, yet said ${ours[1]}%`

const browser = await chromium.launch({ channel: "chrome" })
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } })
await page.goto(pathToFileURL(join(here, "page.html")).href)
await page.evaluate(() => Promise.all([...document.fonts].map(f => f.load())))
const canvas = page.locator("canvas")

const last = Math.ceil(Math.max(one.took, two.took) * FPS / SPEED) + HOLD
const start = Math.round(two.took * FPS / SPEED * .62)            // the first picture shows the middle
const folder = mkdtempSync(join(tmpdir(), "thereyet-demo-"))
for (let i = 0; i <= last; i++) {
  const n = (start + i) % (last + 1) * SPEED
  await page.evaluate(x => demo(x), {
    first: at(one, n), second: at(two, n),
    titles: [["First run", `it learns (shown ${SPEED}x faster)`], ["Second run", "it knows"]],
    command,
    verdict: n > two.took * FPS + 2 ? verdict : null,
  })
  await canvas.screenshot({ path: join(folder, String(i).padStart(4, "0") + ".png") })
}
execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-framerate", String(FPS), "-i", join(folder, "%04d.png"),
  "-vf", "split[a][b];[a]palettegen=max_colors=48:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
  join(docs, "demo.gif")])
await page.evaluate(x => social(x), { command, bar: shorter(at(two, start * SPEED).at(-1)) })
await canvas.screenshot({ path: join(docs, "social.png") })
await browser.close()
rmSync(folder, { recursive: true })
console.log(verdict, "|", last + 1, "pictures")

// The same bar for a narrower window: takes out part of the line, in the same proportion.
function shorter(spans) {
  const line = /\u2501+/
  const length = spans.reduce((n, s) => n + (line.exec(s[0])?.[0].length ?? 0), 0)
  const total = spans.reduce((n, s) => n + s[0].length, 0) - /\s*$/.exec(spans.at(-1)[0])[0].length
  const keep = (length - Math.max(0, total - 60)) / length
  return spans.map(s => [s[0].replace(line, l => l.slice(0, Math.round(l.length * keep))), ...s.slice(1)])
}
