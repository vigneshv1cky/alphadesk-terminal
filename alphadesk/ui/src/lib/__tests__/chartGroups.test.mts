import assert from "node:assert/strict"
import test from "node:test"
import { MIN_SLOT_PX, groupCandles, groupingsFor, pickGrouping } from "../chartGroups.ts"

const NY = "America/New_York"

/** `count` bars `stepMin` minutes apart from `startIso`, prices rising by one. */
function series(startIso: string, stepMin: number, count: number) {
  const t0 = Date.parse(startIso)
  return Array.from({ length: count }, (_, i) => ({
    t: new Date(t0 + i * stepMin * 60_000).toISOString(), o: i, h: i + 0.5, l: i - 0.5, c: i + 0.25,
  }))
}

test("five days of 5-minute bars in a half-width tile become clock-hour groups, not runs of 32 bars", () => {
  // Sunday 20:00 New York to Friday 20:00, around the clock: 1,440 bars.
  const bars = series("2026-11-16T01:00:00Z", 5, 1440)
  const gs = groupingsFor(bars.map(b => b.t), NY, false)
  // ~415px of plot at 4px a candle: hourly would be 120 candles 3.5px apart,
  // so two hours (60) is the finest clock period that keeps 4px.
  const g = pickGrouping(gs, 0, 1439, 415 / MIN_SLOT_PX)
  assert.equal(g.unit, "2h")
  const candles = groupCandles(bars, g, 0, 1439)
  assert.equal(candles.length, 60)
  // Every candle starts on an even New York hour.
  for (const k of candles) {
    const hour = Number(new Intl.DateTimeFormat("en-US", { timeZone: NY, hour: "numeric", hour12: false }).format(new Date(bars[k.a].t))) % 24
    assert.equal(hour % 2, 0, bars[k.a].t)
    assert.equal(new Date(bars[k.a].t).getUTCMinutes(), 0)
  }
})

test("a wider plot of the same five days gets hour candles", () => {
  const bars = series("2026-11-16T01:00:00Z", 5, 1440)
  const gs = groupingsFor(bars.map(b => b.t), NY, false)
  assert.equal(pickGrouping(gs, 0, 1439, 500 / MIN_SLOT_PX).unit, "1h")
  assert.equal(pickGrouping(gs, 0, 1439, 1000 / MIN_SLOT_PX).unit, "30m")
})

test("bars that fit are not merged", () => {
  const bars = series("2026-11-17T14:30:00Z", 5, 50)
  const gs = groupingsFor(bars.map(b => b.t), NY, false)
  const g = pickGrouping(gs, 0, 49, 400 / 6)
  assert.equal(g.unit, "bar")
  assert.equal(groupCandles(bars, g, 0, 49).length, 50)
})

test("a merged candle keeps the first open, the last close, the highest high and the lowest low", () => {
  const bars = [
    { t: "2026-11-17T15:00:00Z", o: 10, h: 12, l: 9, c: 11 },
    { t: "2026-11-17T15:05:00Z", o: 11, h: 20, l: 10, c: 12 },
    { t: "2026-11-17T15:10:00Z", o: 12, h: 13, l: 2, c: 3 },
    { t: "2026-11-17T15:15:00Z", o: 3, h: 5, l: 1, c: 4 },
  ]
  const gs = groupingsFor(bars.map(b => b.t), NY, false)
  // Four bars inside one half hour: 30 minutes is the first unit holding them all,
  // and nothing coarser is built once a single group remains.
  const g = gs[gs.length - 1]
  assert.equal(g.unit, "30m")
  const [k] = groupCandles(bars, g, 0, 3)
  assert.deepEqual({ o: k.o, h: k.h, l: k.l, c: k.c, n: k.n, a: k.a, b: k.b, i: k.i }, { o: 10, h: 20, l: 1, c: 4, n: 4, a: 0, b: 3, i: 1.5 })
})

test("a group is whole even where the view cuts through it, so panning never regroups", () => {
  const bars = series("2026-11-17T14:00:00Z", 5, 48)  // four clock hours
  const g = groupingsFor(bars.map(b => b.t), NY, false).find(x => x.unit === "1h")!
  const a = groupCandles(bars, g, 5, 30)
  const b = groupCandles(bars, g, 7, 32)
  assert.deepEqual(a.map(k => [k.a, k.b]), [[0, 11], [12, 23], [24, 35]])
  assert.deepEqual(b.map(k => [k.a, k.b]), [[0, 11], [12, 23], [24, 35]])
})

test("minute units follow the display zone: an hour starts on the hour the axis shows", () => {
  // India is UTC+5:30, so its hours start at :30 past a UTC hour.
  const bars = series("2026-11-17T14:00:00Z", 5, 36)
  const g = groupingsFor(bars.map(b => b.t), "Asia/Kolkata", false).find(x => x.unit === "1h")!
  const first = groupCandles(bars, g, 0, 35).map(k => new Date(bars[k.a].t).getUTCMinutes())
  assert.deepEqual(first, [0, 30, 30, 30])
})

test("daily bars group into weeks and months by their New York date, whatever the display zone", () => {
  // Daily stamps sit at New York midnight; read in Los Angeles, 1 Dec would be 30 Nov.
  const days: { t: string; o: number; h: number; l: number; c: number }[] = []
  for (let d = Date.UTC(2026, 9, 1); d < Date.UTC(2027, 0, 1); d += 86_400_000) {
    const wd = new Date(d).getUTCDay()
    if (wd === 0 || wd === 6) continue
    days.push({ t: new Date(d + 5 * 3_600_000).toISOString(), o: 1, h: 2, l: 0, c: 1 })
  }
  const gs = groupingsFor(days.map(b => b.t), "America/Los_Angeles", true)
  assert.deepEqual(gs.map(g => g.unit), ["bar", "1w", "1mo", "3mo"])
  const month = gs.find(g => g.unit === "1mo")!
  const firsts = groupCandles(days, month, 0, days.length - 1).map(k => days[k.a].t.slice(0, 10))
  assert.deepEqual(firsts, ["2026-10-01", "2026-11-02", "2026-12-01"])
})

test("units that merge nothing are skipped, and the coarsest is used when nothing fits", () => {
  const bars = series("2026-11-17T14:00:00Z", 5, 24)
  const gs = groupingsFor(bars.map(b => b.t), NY, false)
  assert.ok(!gs.some(g => g.unit === "2m" || g.unit === "5m"))
  assert.equal(pickGrouping(gs, 0, 23, 0.5), gs[gs.length - 1])
})
