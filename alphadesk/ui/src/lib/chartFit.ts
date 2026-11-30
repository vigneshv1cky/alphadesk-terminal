/** One candle is one bar, always (2026-11-30, the owner: "the reason I came
 * back was because we were saying we were a timeframe and we were not";
 * picked "Never merge bars").
 *
 * The interval chip named 5m while a zoomed-out chart drew merged candles —
 * runs of 40 minutes before #189 and clock hours after it — so the label was
 * false and the crosshair read a bar that was not the one drawn. Now nothing
 * is merged, and two rules keep candles from shrinking to ticks instead:
 *
 * - ZOOMING OUT STOPS at MIN_BAR_PX between bars (lib/chartScales.maxSpan).
 * - A RANGE OPENS ON AN INTERVAL THAT FITS the plot at that spacing, picked
 *   here from the bars the range actually returned, so the chip names the
 *   bars on screen. A reader who picks a finer interval by hand keeps it; the
 *   chart shows the newest span that fits and says so.
 *
 * WHY 3PX. At 3px a candle keeps a body about 2px wide, drawn in the soft
 * zoomed-out style the owner picked in #180; any closer is the field of 2.3px
 * ticks they rejected. And it is what lets five days open on hourly bars in a
 * half-width tile (120 bars in ~420px), where 4px would force four-hour bars.
 *
 * Bar counts are MEASURED, not guessed: how many bars a stock prints overnight
 * or a coin prints at all is a fact of the series, so the count at the served
 * interval is scaled to each candidate — exactly for days, weeks and months
 * (distinct dates), in proportion to bar length for intraday. Pure.
 */

export const MIN_BAR_PX = 3

/** How many bars fit across a plot `width` pixels wide. */
export function fitBars(width: number): number {
  return Math.max(5, Math.floor(width / MIN_BAR_PX))
}

/** An intraday interval's length in minutes ("30s", "5m", "1h"), or null for
 * a day or longer. */
export function intervalMinutes(id: string): number | null {
  const m = /^(\d+)(s|m|h)$/.exec(id)
  if (!m) return null
  return Number(m[1]) * ({ s: 1 / 60, m: 1, h: 60 } as Record<string, number>)[m[2]]
}

const DAILY = ["1d", "1wk", "1mo"]

/** Roughly how many `to` bars cover the same span as `times`, which are
 * `from` bars. Infinity when it cannot be told (finer than a daily series). */
export function estimateBars(times: string[], from: string, to: string, timeZone = "America/New_York"): number {
  const n = times.length
  if (!n) return 0
  if (to === from) return n
  const fromMin = intervalMinutes(from), toMin = intervalMinutes(to)
  if (toMin != null) {
    if (fromMin == null) return Infinity
    return Math.ceil((n * fromMin) / toMin)
  }
  if (!DAILY.includes(to)) return Infinity
  const fmt = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" })
  const days = new Set<string>(), weeks = new Set<number>(), months = new Set<string>()
  for (const t of times) {
    const d = fmt.format(new Date(t))
    days.add(d)
    months.add(d.slice(0, 7))
    // Weeks start on Monday; day 0 of the epoch was a Thursday.
    weeks.add(Math.floor((Math.floor(Date.parse(`${d}T00:00:00Z`) / 86_400_000) + 3) / 7))
  }
  return to === "1d" ? days.size : to === "1wk" ? weeks.size : months.size
}

/** The interval a range should be drawn on so its bars fit `fit` across:
 * the finest of `offered` (fine to coarse) whose estimated count fits, or
 * the coarsest when none does. `times` are the range's own bars at `served`.
 *
 * Moving to a FINER interval needs a tenth of room to spare, so a series that
 * lands just over the line at one interval and just under it at the next does
 * not swap back and forth on every refresh. */
export function fittingInterval(times: string[], served: string, offered: string[], fit: number): string {
  const list = offered.length ? offered : [served]
  const at = list.indexOf(served)
  for (let k = 0; k < list.length; k++) {
    const iv = list[k]
    const est = estimateBars(times, served, iv)
    const finer = at >= 0 && k < at
    if (est <= (finer ? fit * 0.9 : fit)) return iv
  }
  return list[list.length - 1]
}

/** The chart's own sentence when the range has more bars than fit, or null.
 * Said in the chart because nothing is merged to make it fit: the newest
 * bars are shown and the rest of the range is reached by dragging. */
export function fitNote(rangeBars: number, fit: number, label: string): string | null {
  if (rangeBars <= fit) return null
  // Two short lines: a half-width tile has room for about 65 characters.
  return `This range is ${rangeBars.toLocaleString("en-US")} bars at ${label}, more than fit.\nShowing the newest · drag right for earlier, or pick a longer bar.`
}

/* ── The picks, remembered for the tab ─────────────────────────────────────
 * The one stateful part of this module. A range's fitting interval is learned
 * from a series the first time it is drawn at a width; remembering it means
 * the next visit, and the board's prefetch, ask for those bars straight away
 * instead of fetching the range's finest bars only to replace them. */

const byWidth = new Map<string, string>()
const latest = new Map<string, string>()

const kind = (symbol: string) => (/[-/]USD[CT]?$/i.test(symbol) ? "coin" : "stock")
const widthKey = (range: string, symbol: string, fit: number) => `${range}|${kind(symbol)}|${Math.round(fit / 20)}`
const baseKey = (range: string, symbol: string) => `${range}|${kind(symbol)}`

/** The interval to ask for: the pick for this width, else the last pick for
 * the range, else null (the server's own default). */
export function rememberedInterval(range: string, symbol: string, fit: number): string | null {
  return (fit ? byWidth.get(widthKey(range, symbol, fit)) : undefined) ?? latest.get(baseKey(range, symbol)) ?? null
}

/** Record a pick. Returns whether it changed anything. */
export function rememberInterval(range: string, symbol: string, fit: number, interval: string): boolean {
  const k = widthKey(range, symbol, fit)
  const changed = byWidth.get(k) !== interval
  byWidth.set(k, interval)
  latest.set(baseKey(range, symbol), interval)
  return changed
}
