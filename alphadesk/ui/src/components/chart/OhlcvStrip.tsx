import { useMemo } from "react"
import type { ChartBar } from "@/lib/api"
import { Flash } from "@/components/terminal"
import { barStamp } from "@/lib/chartTime"

/** The O/H/L/C/V line above the chart, plus the card that follows the
 * crosshair. Both describe the same bar, so they live together — two
 * components reading one hover state is how they drift apart. */
export function OhlcvStrip({ bar, live, symbol, first, at, timeZone = "America/New_York", intraday = true, delayMinutes }: {
  timeZone?: string
  /** Intraday bars show their time; daily and longer show date and year. */
  intraday?: boolean
  /** The series stops this many minutes short of now (a free plan). */
  delayMinutes?: number
  bar: ChartBar | null
  /** True when nothing is hovered and this is the latest bar. */
  live: boolean
  symbol: string
  first: ChartBar | null
  at: { x: number; y: number } | null
}) {
  const compact = useMemo(
    () => new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }), [])
  if (!bar) return null
  const up = bar.c >= bar.o
  const tone = up ? "text-chart-up" : "text-chart-down"
  const stamp = barStamp(bar.t, timeZone, intraday)
  const base = first?.c
  const pct = base ? ((bar.c - base) / Math.abs(base)) * 100 : null

  /* `flash` is opt-in per cell and gated on `live` below, because this strip
     changes for TWO different reasons and only one of them is data. Moving the
     crosshair rewrites every cell, and flashing on a cursor move is precisely
     the noise the house rule exists to prevent. Only the live bar's close is a
     value that moved on its own. */
  const Cell = ({ k, v, flash }: { k: string; v: string; flash?: number }) => (
    <span className="whitespace-nowrap">
      <span className="text-muted-foreground">{k}</span>{" "}
      {flash == null
        ? <span className={`tnum ${tone}`}>{v}</span>
        : <Flash value={flash} className={`tnum ${tone}`}>{v}</Flash>}
    </span>
  )

  return (
    <>
      {/* NEVER WRAP ON HOVER (2026-12-13, owner's 60 fps screen recording on
          Radar SFIX chart): flex-wrap caused the timestamp + "· latest" to
          flip between 1 line (22px) and 2 lines (40px) as the pointer entered,
          moved across bars, or left the chart — bouncing the entire SVG plot
          18px up and down continuously. Keep the OHLCV line strictly single-row
          with fixed height; place the static delay notice on its own line. */}
      <div className="scrollbar-none flex h-[22px] flex-nowrap items-center gap-x-2.5 overflow-x-auto whitespace-nowrap px-1 pb-1 text-caption">
        <Cell k="O" v={bar.o.toFixed(2)} />
        <Cell k="H" v={bar.h.toFixed(2)} />
        <Cell k="L" v={bar.l.toFixed(2)} />
        <Cell k="C" v={bar.c.toFixed(2)} flash={live ? bar.c : undefined} />
        <Cell k="V" v={bar.v == null ? "—" : compact.format(bar.v)} />
        <span className="tnum shrink-0 text-label text-muted-foreground">
          {stamp}{live ? " · latest" : ""}
        </span>
      </div>
      {delayMinutes ? (
        <div className="px-1 pb-1 text-label text-warn"
             title="Your market data plan serves consolidated bars (every exchange) up to this many minutes ago. The dashed provisional line after the last bar is one exchange's prices since then, without volume; real bars replace it as they arrive. A real-time plan removes the delay.">
          bars {delayMinutes} min delayed · dashed line provisional
        </div>
      ) : null}

      {/* The card, only while hovering. Change is measured from the first bar
          in the series — the move across what you are looking at. Previous
          close would be a different claim, and one this cannot check, since a
          range longer than a day has no single previous close.

          The zero-height wrapper is the coordinate bridge: the hover point is
          canvas-relative, and this div sits exactly where the canvas starts,
          so the card can use those coordinates directly instead of carrying
          the strip's own height as a magic offset. */}
      {!live && at && (
        <div className="relative h-0">
        <div
          className="pointer-events-none absolute z-20 rounded-sm border border-card-border bg-card/95 shadow-card px-2.5 py-1.5 backdrop-blur"
          // BELOW the pointer, slightly right: under the crosshair's
          // intersection rather than beside it, so the card trails the cursor
          // without covering the bar being read.
          style={{ left: at.x + 12, top: at.y + 18 }}
        >
          <div className="text-label text-muted-foreground">{stamp}</div>
          <div className="flex items-center gap-1.5 text-caption">
            <span className="h-1.5 w-1.5" style={{ background: "var(--accent)" }} />
            <span className="font-medium">{symbol}</span>
            <span className={`tnum ${pct == null ? "text-muted-foreground" : pct >= 0 ? "text-chart-up" : "text-chart-down"}`}>
              {pct == null ? "—" : `${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%`}
            </span>
          </div>
        </div>
        </div>
      )}
    </>
  )
}
