/** Scale math for the chart renderer.
 *
 * The renderer draws nothing that does not pass through these functions, so a
 * bug here is a chart that is subtly, confidently wrong — an axis off by a
 * pixel is invisible; a log scale that is not really logarithmic is not.
 *
 * Plain assertions over a runner because the frontend has no test harness and
 * one dependency for one file is a poor trade:
 *
 *     pnpm test
 *
 * Node strips the types itself, so this still costs no dependency. That is
 * also why the relative imports below carry an explicit `.ts`: type stripping
 * does no extension guessing, and without it Node cannot resolve them — which
 * is what left this file unrunnable, and therefore unrun, until now. The `@/`
 * aliases it pulls in transitively are type-only, so they erase before Node
 * ever has to resolve them.
 */
import assert from "node:assert/strict"
import test from "node:test"
import { paneExtent, sessionKind, sessionLayout } from "../../components/chart/panes.ts"
import {
  indexToX, xToIndex, priceToY, yToPrice, niceStep, priceTicks,
  padRange, padRangeInset, zoomAt, visibleExtent, scaledRange,
  clampView, maxSpan,
} from "../chartScales.ts"

let pass = 0, fail = 0
const ok = (name, cond, extra = "") => {
  if (cond) { pass++; console.log(`  ✓ ${name}`) }
  else { fail++; console.log(`  ✗ ${name} ${extra}`) }
}
const near = (a, b, eps = 1e-6) => Math.abs(a - b) < eps

const s = { from: 0, to: 100, width: 1000, height: 400, min: 100, max: 200 }

console.log("index <-> x")
ok("left edge maps to 0", near(indexToX(s, 0), 0))
ok("right edge maps to width", near(indexToX(s, 100), 1000))
ok("round trips", near(xToIndex(s, indexToX(s, 37.5)), 37.5))

console.log("price <-> y (inverted)")
ok("max sits at the top", near(priceToY(s, 200), 0))
ok("min sits at the bottom", near(priceToY(s, 100), 400))
ok("midpoint centres", near(priceToY(s, 150), 200))
ok("round trips", near(yToPrice(s, priceToY(s, 172.5)), 172.5))
ok("a flat series centres rather than pinning to an edge",
   near(priceToY({ ...s, min: 5, max: 5 }, 5), 200))

console.log("log scale")
const ls = { ...s, min: 10, max: 1000 }
ok("equal ratios take equal space",
   near(priceToY(ls, 100, true), 200, 1e-6),
   `got ${priceToY(ls, 100, true)}`)
ok("log round trips", near(yToPrice(ls, priceToY(ls, 250, true), true), 250, 1e-6))

console.log("ticks")
ok("nice steps snap to 1/2/2.5/5", niceStep(0.3) === 0.5 && niceStep(3) === 5 && niceStep(12) === 20,
   `${niceStep(0.3)} ${niceStep(3)} ${niceStep(12)}`)
const t = priceTicks(100, 200)
ok("ticks land inside the range", t.every(v => v >= 100 && v <= 200))
ok("ticks are evenly spaced", new Set(t.slice(1).map((v, i) => (v - t[i]).toFixed(6))).size === 1)
ok("an inverted range yields none", priceTicks(200, 100).length === 0)
ok("a degenerate range does not hang", priceTicks(5, 5).length === 0)

console.log("padding")
ok("pads both sides", (() => { const p = padRange(100, 200); return p.min < 100 && p.max > 200 })())
ok("a flat range still gets width", (() => { const p = padRange(50, 50); return p.max > p.min })())
ok("inset padding keeps the top of the series below the inset", (() => {
  const h = 400, inset = 92
  const p = padRangeInset(100, 200, inset, h)
  const topPx = (p.max - 200) / (p.max - p.min) * h
  return topPx >= inset - 1e-6 && p.min === padRange(100, 200).min
})())
ok("no inset is the plain padding", (() => {
  const a = padRangeInset(100, 200, 0, 400), b = padRange(100, 200)
  return a.min === b.min && a.max === b.max
})())

console.log("zoom")
const z = zoomAt(s, 50, 0.5, 100)
ok("zooming in narrows the span", (z.to - z.from) < 100)
ok("the anchored bar stays put",
   near(indexToX({ ...s, ...z }, 50), indexToX(s, 50), 0.5),
   `${indexToX({ ...s, ...z }, 50)} vs ${indexToX(s, 50)}`)
ok("cannot zoom past a floor", (() => {
  let v = { from: 0, to: 100 }
  for (let i = 0; i < 40; i++) v = zoomAt({ ...s, ...v }, 50, 0.5, 100)
  return (v.to - v.from) >= 5
})())

console.log("visible extent")
const bars = Array.from({ length: 50 }, (_, i) => ({ h: 100 + i, l: 90 + i }))
const e = visibleExtent(bars, 10, 20)
ok("tracks only what is on screen", e.min === 100 && e.max === 120, JSON.stringify(e))
ok("an empty series does not explode", (() => { const x = visibleExtent([], 0, 10); return Number.isFinite(x.min) })())

console.log("pane extents")
const hist = (vals) => ({ id: "x", height: 60, series: [{ kind: "histogram", color: "#000",
  points: vals.map((v, i) => ({ t: String(i), v })) }] })
const lineP = (vals) => ({ id: "x", height: 60, series: [{ kind: "line", color: "#000",
  points: vals.map((v, i) => ({ t: String(i), v })) }] })
const a = paneExtent(hist([100, 500, 900]))
ok("a positive histogram floors at exactly zero", a.min === 0, JSON.stringify(a))
ok("and still pads its top", a.max > 900)
const b = paneExtent(hist([-50, 20, 80]))
ok("a signed histogram (MACD) pads both ways", b.min < -50 && b.max > 80)
ok("a line pane pads both sides", (() => { const c = paneExtent(lineP([10, 20])); return c.min < 10 && c.max > 20 })())
ok("a fixed range (RSI 0-100) is untouched",
   (() => { const d = paneExtent({ id: "rsi", height: 60, range: { min: 0, max: 100 }, series: [] })
            return d.min === 0 && d.max === 100 })())

console.log(`\n${pass} passed, ${fail} failed`)
// The plain assertions above run as the file is evaluated; this is how they
// reach the runner. It used to be `process.exit`, which ended the process
// before node's own test blocks — every one below this line — had run at
// all (2026-09-16). They had also never been imported, so they would have
// thrown had they ever executed.
test("the scale assertions above all held", () => {
  assert.equal(fail, 0, `${fail} scale assertion(s) failed — see the log above`)
})


test("the view overscrolls a little past both ends, never more", () => {
  // 100 bars, a 40-bar window. Past the newest: 30% of the span.
  assert.deepEqual(clampView(80, 120, 100), { from: 72, to: 112 })
  // Past the oldest: the same 30% (2026-10-14, the owner: match the right). It
  // was a whole screenful while older pages loaded behind the reader, and no
  // pages are fetched any more.
  assert.deepEqual(clampView(-30, 10, 100), { from: -12, to: 28 })
  assert.deepEqual(clampView(-60, -20, 100), { from: -12, to: 28 })
  // Inside the series, untouched.
  assert.deepEqual(clampView(10, 50, 100), { from: 10, to: 50 })
})

test("both ends keep room to push into", () => {
  // Neither end is locked: the reader can push the series a third of a
  // screen past the live edge and a whole screen past the oldest bar. The
  // void that a zoom-out used to leave beside the live price is fixed where
  // it was caused, in zoomAt, not by walling the edge off (2026-09-16).
  const wide = clampView(2_000, 5_000, 4_000)
  assert.equal(wide.to - 4_000, 900)                  // 30% of the span
  assert.equal(wide.to - wide.from, 3_000)            // the zoom level is untouched
  // The LEFT matches the right: 30% of the span (2026-10-14; it was a
  // screenful while older pages were fetched behind the reader).
  const back = clampView(-5_000, -2_000, 4_000)
  assert.equal(back.from, -900)
  assert.equal(back.to - back.from, 3_000)
  // A tight window keeps the proportional margin: 30% of 40 bars is 12.
  assert.deepEqual(clampView(80, 120, 100), { from: 72, to: 112 })
})

// Sessions: the four US equity sessions by ET minute of day.
ok("03:59 is overnight", sessionKind(3 * 60 + 59) === "night")
ok("04:00 is pre-market", sessionKind(4 * 60) === "pre")
ok("09:30 is regular", sessionKind(9 * 60 + 30) === "regular")
ok("16:00 is after-hours", sessionKind(16 * 60) === "after")
// 8–9pm ET is the exchanges' maintenance pause: ATSs only (2026-12-07).
ok("20:00 is the overnight pause", sessionKind(20 * 60) === "paused")
ok("20:59 is still the pause", sessionKind(20 * 60 + 59) === "paused")
ok("21:00 is overnight", sessionKind(21 * 60) === "night")
ok("a run of overnight bars becomes one night band", (() => {
  // 21:00 ET on a September day is 01:00Z the next day.
  const bars = ["2026-09-09T01:00:00Z", "2026-09-09T01:01:00Z", "2026-09-09T13:30:00Z"].map(t => ({ t }))
  const l = sessionLayout(bars)
  return l.bands.length === 1 && l.bands[0].kind === "night" && l.bands[0].from === 0 && l.bands[0].to === 2
})())

ok("Saturday and Sunday are the weekend band, until Sunday's overnight session", (() => {
  // Sat 2026-09-19 12:00 ET = 16:00Z; Sun 19:59 ET = 23:59Z; Sun 20:00 ET = Mon 00:00Z;
  // Sun 21:00 ET = Mon 01:00Z; Mon 09:30 ET = 13:30Z. The week opens with the
  // exchanges' 8–9pm pause, which is its own band (2026-12-07).
  const bars = ["2026-09-19T16:00:00Z", "2026-09-20T23:59:00Z", "2026-09-21T00:00:00Z",
                "2026-09-21T01:00:00Z", "2026-09-21T13:30:00Z"].map(t => ({ t }))
  const l = sessionLayout(bars)
  return l.bands.length === 3
    && l.bands[0].kind === "weekend" && l.bands[0].from === 0 && l.bands[0].to === 2
    && l.bands[1].kind === "paused" && l.bands[1].from === 2 && l.bands[1].to === 3
    && l.bands[2].kind === "night" && l.bands[2].from === 3 && l.bands[2].to === 4
})())

import { priceTicksLog } from "../chartScales.ts"
import { volumeColumns } from "../../components/chart/panes.ts"

ok("log ticks are 1-2-5 per decade", (() => {
  const t = priceTicksLog(10, 1000)
  return t.includes(10) && t.includes(20) && t.includes(50) && t.includes(100) && t.includes(500) && t.includes(1000)
})())
ok("log ticks thin to decades across a wide range", (() => {
  const t = priceTicksLog(1, 1e7)
  return t.length <= 12 && t.every(v => Math.abs(Math.log10(v) - Math.round(Math.log10(v))) < 1e-9)
})())
ok("a narrow log range falls back to the linear ladder", (() => {
  const t = priceTicksLog(100, 104)
  return t.length >= 3 && t[0] >= 100 && t[t.length - 1] <= 104
})())
ok("volume columns hold still when the view moves one bar", (() => {
  const entries = Array.from({ length: 140 }, (_, i) => ({ i, v: 1 + (i % 7), up: i % 2 === 0 }))
  const a = volumeColumns(entries, { from: 0, to: 140, width: 420, height: 0, min: 0, max: 0 })
  const b = volumeColumns(entries, { from: 1, to: 141, width: 420, height: 0, min: 0, max: 0 })
  // One column per bar, the same values; only x moved by one bar's width.
  return a.length === 140 && a.map(c => c.v).join(",") === b.map(c => c.v).join(",")
    && Math.abs((a[3].x - b[3].x) - 3) < 1e-6
})())


test("an empty screen past the oldest bar keeps the price scale steady", () => {
  const bars = [{ h: 11, l: 9 }, { h: 12, l: 10 }, { h: 13, l: 11 }]
  // Over the series: its own high and low.
  assert.deepEqual(visibleExtent(bars, 0, 2), { min: 9, max: 13 })
  // Pulled onto blank canvas before the first bar, waiting for a page: the
  // nearest bar holds the scale, rather than the axis collapsing to 0-1 and
  // throwing the price line off the pane.
  assert.deepEqual(visibleExtent(bars, -400, -50), { min: 9, max: 11 })
  // Past the live edge, the last bar does the same.
  assert.deepEqual(visibleExtent(bars, 50, 400), { min: 11, max: 13 })
  // No bars at all is still the neutral axis.
  assert.deepEqual(visibleExtent([], 0, 10), { min: 0, max: 1 })
})

test("a price scale set by hand stretches about its own middle", () => {
  // The gutter drag holds an absolute range, so panning through history
  // cannot move it (2026-09-16 recording).
  const r = { min: 100, max: 200 }
  assert.deepEqual(scaledRange(r, 1), r)
  assert.deepEqual(scaledRange(r, 2), { min: 125, max: 175 })       // closing in
  assert.deepEqual(scaledRange(r, 0.5), { min: 50, max: 250 })      // opening up
  // Opened far enough, a price scale may run below zero — theirs shows minus
  // twenty on a four-dollar stock, and the axis is the reader's to set.
  assert.ok(scaledRange({ min: 4, max: 6 }, 0.125).min < 0)
})

test("on a log axis it stretches about the log middle", () => {
  // The linear centre of 10 to 1,000 is 505, which sits near the top of a
  // log pane; stretching about it ran the series off the bottom.
  const { min, max } = scaledRange({ min: 10, max: 1_000 }, 2, true)
  assert.ok(Math.abs(min - 31.6227766) < 1e-6 && Math.abs(max - 316.227766) < 1e-4)
  // Nonsense in, the range back unchanged rather than an inverted axis.
  assert.deepEqual(scaledRange({ min: 5, max: 5 }, 2), { min: 5, max: 5 })
  assert.deepEqual(scaledRange({ min: 1, max: 2 }, 0), { min: 1, max: 2 })
})


test("zooming out over blank canvas holds the live edge, not the emptiness", () => {
  // 4,000 bars, a 1,000-bar window at the live edge with the usual 5% gap,
  // and the wheel turned three times with the cursor out in that gap. Held
  // on the cursor, the blank grew its SHARE of the screen every turn until
  // the last bar sat a third of the way in and stayed there — the void in
  // the recording of 2026-09-16. Anchored at the newest bar instead, the gap
  // stays the same slice of the view, which is the same number of pixels.
  // A plot wide enough (15,000px) that the 3px floor is not what stops it.
  let v = { from: 3_050, to: 4_050 }
  for (let i = 0; i < 3; i++) {
    const s = { ...v, width: 15_000, height: 0, min: 0, max: 0 }
    v = zoomAt(s, 4_040, 2, 4_000)                    // cursor past the last bar
    const span = v.to - v.from
    assert.ok(Math.abs((v.to - 4_000) / span - 0.05) < 0.001,
      `turn ${i + 1}: the gap is ${((v.to - 4_000) / span * 100).toFixed(1)}% of the view`)
  }
  // It zoomed out, and stopped at the whole series plus its two gaps
  // (2026-10-14): 4,000 bars x 1.10, not the 8,000 three turns would reach.
  assert.equal(v.to - v.from, 4_400)
})

test("zooming out stops when bars reach 3px apart, never by merging them", () => {
  // 1,440 bars in a 420px plot: at most 140 fit, whatever the wheel does.
  let v = { from: 1_340, to: 1_440 }
  for (let i = 0; i < 10; i++) v = zoomAt({ ...v, width: 420, height: 0, min: 0, max: 0 }, 1_400, 2, 1_440)
  assert.equal(v.to - v.from, 140)
  assert.equal(maxSpan(1_440, 420), 140)
  // With no width the old rule stands: the whole series and its gaps.
  assert.equal(maxSpan(1_440), 1_440 * 1.1)
})

test("inside the series the bar under the cursor still stays put", () => {
  const s = { from: 3_050, to: 4_050, width: 900, height: 0, min: 0, max: 0 }
  const held = zoomAt(s, 3_500, 2, 4_000)
  assert.ok(Math.abs((3_500 - held.from) / (held.to - held.from) - 0.45) < 0.01)
})

test("a vertical drag moves the price range with the hand, keeping its width", async () => {
  const { shiftedRange } = await import("../chartScales.ts")
  // Down 100px on a 400px pane over 100–200: a quarter of the range, up the axis.
  assert.deepEqual(shiftedRange({ min: 100, max: 200 }, 100, 400), { min: 125, max: 225 })
  assert.deepEqual(shiftedRange({ min: 100, max: 200 }, -100, 400), { min: 75, max: 175 })
  assert.deepEqual(shiftedRange({ min: 100, max: 200 }, 0, 400), { min: 100, max: 200 })
  // Log: the same proportion at every price — the ratio max/min is kept.
  const log = shiftedRange({ min: 10, max: 1000 }, 200, 400, true)
  assert.ok(Math.abs(log.max / log.min - 100) < 1e-9)
  assert.ok(Math.abs(log.min - 100) < 1e-9)                    // half the pane: one decade of two
  // Nothing to move: a broken range or a pane with no height comes back as given.
  assert.deepEqual(shiftedRange({ min: 5, max: 5 }, 50, 400), { min: 5, max: 5 })
  assert.deepEqual(shiftedRange({ min: 1, max: 2 }, 50, 0), { min: 1, max: 2 })
})
