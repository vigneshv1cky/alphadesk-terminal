/** Candles merged by CLOCK TIME when the chart is zoomed out (2026-11-28, the
 * owner: "i dont like how when zoomed out in chart, it looks like small";
 * picked "A" of drafts drawn on the real chart: "at least 4 px apart").
 *
 * Zoomed out, a series has more bars than the plot can show as candles. They
 * used to be folded in runs of 1, 2, 4, 8… bars so candles sat at least 2px
 * apart (lib/chartBuckets, 2026-10-05, removed with this change): five days of 5-minute bars in a
 * half-width tile became ~180 candles of 40 minutes with 1.4px bodies — a field
 * of ticks. Now:
 *
 * - candles sit at least MIN_SLOT_PX (4px) apart, so a body is ~2.5px or more;
 * - a merged candle is a REAL PERIOD on the clock — 10 or 15 minutes, half an
 *   hour, an hour, 2 or 4 hours, a day, a week, a month, a quarter, a year —
 *   never a run of 16 or 32 bars, which read as 80 minutes or 2h40m and could
 *   straddle a session edge;
 * - the volume pane folds into the SAME groups, so each column sits under its
 *   candle.
 *
 * The groups are fixed in the data (each bar's group is decided by its own
 * timestamp), so panning moves candles without regrouping them, and zooming
 * regroups only when the unit steps — the property that kept the old folding
 * from shimmering.
 *
 * Minute units are read in the chart's display time zone, so an hour candle
 * starts on an hour the axis shows. Day and coarser units of a DAILY series
 * are read in New York: a daily bar is stamped at the exchange's midnight,
 * and read in a zone west of it, 1 November would fall into October. Pure,
 * apart from Intl.
 */

export const MIN_SLOT_PX = 4

export interface Grouping {
  /** The unit's id: "bar" (no merging), "15m", "1h", "1d", "1w", "1mo"… */
  unit: string
  /** Each bar's group, numbered 0, 1, 2… in order (never decreasing). */
  gid: Int32Array
  /** The first bar of each group, plus one final entry: the bar count. */
  start: Int32Array
}

export interface GroupCandle {
  /** Index of the group's middle, in the units of the bar list (may be .5). */
  i: number
  /** First and last bar of the group. */
  a: number
  b: number
  o: number
  h: number
  l: number
  c: number
  /** Bars folded into this candle. */
  n: number
}

type Key = (localMs: number) => number

const MIN = 60_000
const DAY = 86_400_000
const minutes = (u: number): Key => L => Math.floor(L / (MIN * u))
const UNITS: { id: string; key: Key; daily: boolean }[] = [
  { id: "2m", key: minutes(2), daily: false },
  { id: "5m", key: minutes(5), daily: false },
  { id: "10m", key: minutes(10), daily: false },
  { id: "15m", key: minutes(15), daily: false },
  { id: "30m", key: minutes(30), daily: false },
  { id: "1h", key: minutes(60), daily: false },
  { id: "2h", key: minutes(120), daily: false },
  { id: "4h", key: minutes(240), daily: false },
  { id: "1d", key: L => Math.floor(L / DAY), daily: true },
  // Weeks start on Monday: day 0 of the epoch was a Thursday.
  { id: "1w", key: L => Math.floor((Math.floor(L / DAY) + 3) / 7), daily: true },
  { id: "1mo", key: L => { const d = new Date(L); return d.getUTCFullYear() * 12 + d.getUTCMonth() }, daily: true },
  { id: "3mo", key: L => { const d = new Date(L); return d.getUTCFullYear() * 4 + Math.floor(d.getUTCMonth() / 3) }, daily: true },
  { id: "1y", key: L => new Date(L).getUTCFullYear(), daily: true },
]

/** Milliseconds to add to a UTC instant to read it as wall-clock time in
 * `timeZone`. One Intl call per half hour of the series, not per bar. */
function offsetReader(timeZone: string): (t: number) => number {
  const fmt = new Intl.DateTimeFormat("en-US", {
    timeZone, hour12: false, year: "numeric", month: "numeric", day: "numeric",
    hour: "numeric", minute: "numeric", second: "numeric",
  })
  const cache = new Map<number, number>()
  return (t: number) => {
    const slot = Math.floor(t / 1_800_000)
    let off = cache.get(slot)
    if (off == null) {
      const at = slot * 1_800_000
      const p = fmt.formatToParts(new Date(at))
      const g = (k: string) => Number(p.find(x => x.type === k)?.value ?? 0)
      // Intl writes midnight as hour 24 under hour12:false.
      off = Date.UTC(g("year"), g("month") - 1, g("day"), g("hour") % 24, g("minute"), g("second")) - at
      cache.set(slot, off)
    }
    return off
  }
}

function build(unit: string, keys: ArrayLike<number>): Grouping {
  const n = keys.length
  const gid = new Int32Array(n)
  const starts: number[] = []
  let g = -1, prev = NaN
  for (let i = 0; i < n; i++) {
    if (keys[i] !== prev) { g++; starts.push(i); prev = keys[i] }
    gid[i] = g
  }
  starts.push(n)
  return { unit, gid, start: Int32Array.from(starts) }
}

/** Every useful grouping of a series, finest first: the bars themselves, then
 * each clock unit that actually merges something more than the one before
 * it (a 2-minute unit over 5-minute bars merges nothing and is skipped).
 * Built once per series; `daily` says the bars are a day or longer. */
export function groupingsFor(times: string[], timeZone: string, daily: boolean): Grouping[] {
  const n = times.length
  const ms = times.map(t => Date.parse(t))
  const out: Grouping[] = [build("bar", Int32Array.from({ length: n }, (_, i) => i))]
  if (!n) return out
  const read = offsetReader(daily ? "America/New_York" : timeZone)
  const local = ms.map(t => t + read(t))
  let groups = n
  for (const u of UNITS) {
    if (daily && !u.daily) continue
    const g = build(u.id, local.map(u.key))
    const count = g.start.length - 1
    if (count < groups) { out.push(g); groups = count }
    if (count <= 1) break
  }
  return out
}

/** The finest grouping that puts no more than `columns` candles over bars
 * `lo` to `hi`, or the coarsest there is. */
export function pickGrouping(gs: Grouping[], lo: number, hi: number, columns: number): Grouping {
  const cols = Math.max(1, Math.floor(columns))
  for (const g of gs) {
    if (!g.gid.length) return g
    const a = Math.max(0, Math.min(lo, g.gid.length - 1)), b = Math.max(0, Math.min(hi, g.gid.length - 1))
    if (g.gid[b] - g.gid[a] + 1 <= cols) return g
  }
  return gs[gs.length - 1]
}

/** The candles of the groups that touch bars `lo` to `hi`. A group is always
 * whole, even where it reaches past either end: first open, last close,
 * highest high, lowest low. */
export function groupCandles(
  bars: { o: number; h: number; l: number; c: number }[],
  g: Grouping, lo: number, hi: number,
): GroupCandle[] {
  const n = Math.min(bars.length, g.gid.length)
  if (!n || hi < lo) return []
  const first = g.gid[Math.max(0, Math.min(lo, n - 1))]
  const last = g.gid[Math.max(0, Math.min(hi, n - 1))]
  const out: GroupCandle[] = []
  for (let k = first; k <= last; k++) {
    const a = g.start[k], b = Math.min(n, g.start[k + 1]) - 1
    if (b < a) continue
    const f = bars[a]
    let h = f.h, l = f.l
    for (let j = a + 1; j <= b; j++) {
      const x = bars[j]
      if (x.h > h) h = x.h
      if (x.l < l) l = x.l
    }
    out.push({ i: (a + b) / 2, a, b, o: f.o, h, l, c: bars[b].c, n: b - a + 1 })
  }
  return out
}
