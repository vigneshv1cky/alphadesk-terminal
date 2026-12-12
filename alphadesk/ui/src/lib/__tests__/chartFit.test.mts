import assert from "node:assert/strict"
import test from "node:test"
import { MIN_BAR_PX, estimateBars, fitBars, fitNote, fittingInterval, intervalMinutes, rememberInterval, rememberedInterval } from "../chartFit.ts"

const INTRADAY = ["1m", "2m", "5m", "15m", "30m", "1h", "4h"]

/** `count` timestamps `stepMin` minutes apart from `startIso`. */
const times = (startIso: string, stepMin: number, count: number) => {
  const t0 = Date.parse(startIso)
  return Array.from({ length: count }, (_, i) => new Date(t0 + i * stepMin * 60_000).toISOString())
}

test("a half-width tile fits about 140 bars at the 3px floor", () => {
  assert.equal(MIN_BAR_PX, 3)
  assert.equal(fitBars(420), 140)
  assert.equal(fitBars(1150), 383)
})

test("interval lengths", () => {
  assert.equal(intervalMinutes("5m"), 5)
  assert.equal(intervalMinutes("4h"), 240)
  assert.equal(intervalMinutes("1d"), null)
})

test("five days of 5-minute bars around the clock open on hourly bars in a half-width tile", () => {
  const five = times("2026-11-16T01:00:00Z", 5, 1440)
  assert.equal(fittingInterval(five, "5m", INTRADAY, fitBars(420)), "1h")
})

test("the same five days on a full-width chart open on 30-minute bars", () => {
  const five = times("2026-11-16T01:00:00Z", 5, 1440)
  assert.equal(fittingInterval(five, "5m", INTRADAY, fitBars(1150)), "30m")
})

test("a range that already fits keeps its bar", () => {
  // One regular session: 78 five-minute bars. In one-minute bars it would be 390,
  // which does not fit 140, so the five-minute bar stays.
  const day = times("2026-11-17T14:30:00Z", 5, 78)
  assert.equal(fittingInterval(day, "5m", INTRADAY, fitBars(420)), "5m")
  // On a full-width chart there is room for two-minute bars (195 of 383).
  assert.equal(fittingInterval(day, "5m", INTRADAY, fitBars(1150)), "2m")
})

test("moving finer needs room to spare, so the pick does not flip on every refresh", () => {
  // 120 hourly bars; 4 x 30 = 240 half-hours would not fit 230, and 120 fits.
  const hourly = times("2026-11-16T01:00:00Z", 60, 120)
  assert.equal(fittingInterval(hourly, "1h", INTRADAY, 230), "1h")
  // With plenty of room it does step finer.
  assert.equal(fittingInterval(hourly, "1h", INTRADAY, 400), "30m")
})

test("daily bars count weeks and months exactly, by their dates", () => {
  const days: string[] = []
  for (let d = Date.UTC(2021, 11, 1); d < Date.UTC(2026, 10, 27); d += 86_400_000) {
    const wd = new Date(d).getUTCDay()
    if (wd !== 0 && wd !== 6) days.push(new Date(d + 5 * 3_600_000).toISOString())
  }
  assert.equal(estimateBars(days, "1d", "1mo"), 60)
  assert.ok(Math.abs(estimateBars(days, "1d", "1wk") - 260) <= 2)
  // Five years of days do not fit 140; weeks do not either; months do.
  assert.equal(fittingInterval(days, "1d", ["1d", "1wk", "1mo"], 140), "1mo")
  assert.equal(fittingInterval(days, "1d", ["1d", "1wk", "1mo"], 383), "1wk")
})

test("nothing finer than a daily series is guessed at", () => {
  const days = times("2026-01-05T05:00:00Z", 1440, 30)
  assert.equal(estimateBars(days, "1d", "1h"), Infinity)
})

test("the coarsest offered bar is used when nothing fits", () => {
  const many = times("2026-11-16T01:00:00Z", 1, 20_000)
  assert.equal(fittingInterval(many, "1m", ["1m", "5m"], 140), "5m")
})

test("the chart says what it is showing when the range does not fit", () => {
  assert.equal(fitNote(120, 140, "1 hour"), null)
  assert.equal(fitNote(1440, 140, "5 min"), "This range is 1,440 bars at 5 min, more than fit.\nShowing the newest · drag right for earlier, or pick a longer bar.")
})

test("a pick is remembered per width, and the last one stands in for a width not seen yet", () => {
  assert.equal(rememberedInterval("5D", "AAPL", 140), null)
  assert.equal(rememberInterval("5D", "AAPL", 140, "1h"), true)
  assert.equal(rememberInterval("5D", "AAPL", 140, "1h"), false)
  assert.equal(rememberedInterval("5D", "MSFT", 140), "1h")
  assert.equal(rememberedInterval("5D", "MSFT", 383), "1h")       // not seen at this width: the last pick
  rememberInterval("5D", "MSFT", 383, "30m")
  assert.equal(rememberedInterval("5D", "AAPL", 140), "1h")
  assert.equal(rememberedInterval("5D", "AAPL", 383), "30m")
  assert.equal(rememberedInterval("5D", "BTC-USD", 140), null)     // a coin is its own kind
})

test("weekly and monthly bars expand when estimating finer daily-family bars, never oscillating", () => {
  // Build 1Y and 5Y daily, weekly, and monthly series for both stocks (weekdays) and coins (7 days).
  const buildSeries = (startUtc: number, endUtc: number, coin: boolean) => {
    const d1: string[] = []
    for (let t = startUtc; t < endUtc; t += 86_400_000) {
      const wd = new Date(t).getUTCDay()
      if (coin || (wd !== 0 && wd !== 6)) d1.push(new Date(t + 5 * 3_600_000).toISOString())
    }
    const w1: string[] = [], m1: string[] = []
    const seenW = new Set<number>(), seenM = new Set<string>()
    for (const iso of d1) {
      const day = iso.slice(0, 10)
      const wk = Math.floor((Math.floor(Date.parse(`${day}T00:00:00Z`) / 86_400_000) + 3) / 7)
      if (!seenW.has(wk)) { seenW.add(wk); w1.push(iso) }
      const mo = day.slice(0, 7)
      if (!seenM.has(mo)) { seenM.add(mo); m1.push(iso) }
    }
    return { "1d": d1, "1wk": w1, "1mo": m1 } as Record<string, string[]>
  }

  const offered = ["1d", "1wk", "1mo"]
  const cases: [string, Record<string, string[]>, boolean][] = [
    ["1Y stock", buildSeries(Date.UTC(2025, 11, 11), Date.UTC(2026, 11, 11), false), false],
    ["5Y stock", buildSeries(Date.UTC(2021, 11, 11), Date.UTC(2026, 11, 11), false), false],
    ["1Y coin", buildSeries(Date.UTC(2025, 11, 11), Date.UTC(2026, 11, 11), true), true],
    ["5Y coin", buildSeries(Date.UTC(2021, 11, 11), Date.UTC(2026, 11, 11), true), true],
  ]

  // The exact Portfolio 1Y case that glitched: 52 weekly bars on a half-width tile (~150 slots) must stay 1wk.
  const y1 = cases[0][1]
  assert.equal(fittingInterval(y1["1d"], "1d", offered, 150, false), "1wk")
  assert.equal(fittingInterval(y1["1wk"], "1wk", offered, 150, false), "1wk")
  // Widening to a full-width /chart (383 slots) still steps back down from 1wk to 1d cleanly.
  assert.equal(fittingInterval(y1["1wk"], "1wk", offered, 383, false), "1d")

  // Exhaustive convergence check across every integer width from 20 to 2000 bars:
  // starting from any interval must converge to a fixed point with zero oscillation,
  // and starting from the server default (1d) settles in at most one step.
  for (const [label, series, coin] of cases) {
    for (let fit = 20; fit <= 2000; fit += 1) {
      const fromDay = fittingInterval(series["1d"], "1d", offered, fit, coin)
      assert.equal(
        fittingInterval(series[fromDay], fromDay, offered, fit, coin),
        fromDay,
        `${label} oscillated from 1d at fit=${fit}: 1d -> ${fromDay}`,
      )
      for (const start of offered) {
        let cur = start
        const seen = new Set<string>([cur])
        for (let step = 0; step < 3; step++) {
          const next = fittingInterval(series[cur], cur, offered, fit, coin)
          if (next === cur) break
          assert.ok(!seen.has(next), `${label} cycled at fit=${fit} from ${start}: ${[...seen, next].join(" -> ")}`)
          seen.add(next)
          cur = next
        }
        assert.equal(
          fittingInterval(series[cur], cur, offered, fit, coin),
          cur,
          `${label} did not reach a fixed point at fit=${fit} from ${start}: ended on ${cur}`,
        )
      }
    }
  }
})
