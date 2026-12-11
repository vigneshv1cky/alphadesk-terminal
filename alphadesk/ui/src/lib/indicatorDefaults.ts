import { indicatorDef, newIndicator, type Indicator, type IndicatorType } from "@/lib/indicators"
import { normalizeIndicator } from "@/lib/chartPrefs"

/** WHAT A NEW INDICATOR STARTS AS, WHEN THE READER HAS SAID (2026-12-11, the
 * owner: "in chart, no way to set default for diagrams").
 *
 * An indicator's settings could be changed one instance at a time and that
 * was all: a reader who wants every moving average at 50 bars and a heavier
 * line set it again on each one, on every chart. The settings dialog's
 * "Defaults" button only ever went back to the catalogue's own numbers.
 *
 * A default is one instance's inputs, colour and weight, kept per indicator
 * TYPE. Adding that type starts from it; so does the dialog's Reset. It is
 * cleaned on the way in and on the way out through the same gate the saved
 * chart goes through, so a default written by an older build, or edited by
 * hand, can never put an out-of-range length on a chart.
 *
 * KEPT IN THIS BROWSER. The account keeps the chart's reading setup, its
 * layouts and its templates under fixed names (the server refuses any other),
 * and this is not one of them yet; until it is, a default set here is not on
 * another device.
 */

const KEY = "alphadesk.chart.defaults"

export type IndicatorDefault = { params: Record<string, number>; color?: string; width?: number }

function clean(type: string, raw: unknown): IndicatorDefault | null {
  const ind = normalizeIndicator({ ...(raw && typeof raw === "object" ? raw : {}), type, id: "default" })
  if (!ind) return null
  const out: IndicatorDefault = { params: ind.params }
  if (ind.color) out.color = ind.color
  if (ind.width) out.width = ind.width
  return out
}

export function readIndicatorDefaults(): Partial<Record<IndicatorType, IndicatorDefault>> {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Record<string, unknown>
    const out: Partial<Record<IndicatorType, IndicatorDefault>> = {}
    for (const [type, v] of Object.entries(raw && typeof raw === "object" ? raw : {})) {
      const d = clean(type, v)
      if (d) out[type as IndicatorType] = d
    }
    return out
  } catch { return {} }
}

function write(all: Partial<Record<IndicatorType, IndicatorDefault>>) {
  try { localStorage.setItem(KEY, JSON.stringify(all)) } catch { /* storage blocked: the default lasts the visit */ }
}

/** This instance's settings become what its type starts as. */
export function saveIndicatorDefault(ind: Indicator) {
  const d = clean(ind.type, ind)
  if (d) write({ ...readIndicatorDefaults(), [ind.type]: d })
}

/** Back to the catalogue's own numbers for this type. */
export function forgetIndicatorDefault(type: IndicatorType) {
  const { [type]: _gone, ...rest } = readIndicatorDefaults()
  write(rest)
}

/** A new instance of a type: the reader's default where one is set, the
 * catalogue's otherwise. */
export function startIndicator(type: IndicatorType): Indicator {
  const d = readIndicatorDefaults()[type]
  const ind = newIndicator(type, d?.params, d?.color)
  if (d?.width) ind.width = d.width
  return ind
}

/** Whether an instance is already exactly what its type starts as. */
export function isIndicatorDefault(ind: Indicator): boolean {
  const d = readIndicatorDefaults()[ind.type]
  if (!d) return false
  const def = indicatorDef(ind.type)
  return def.params.every(p => (ind.params[p.key] ?? p.def) === (d.params[p.key] ?? p.def))
    && (ind.color ?? null) === (d.color ?? null) && (ind.width ?? null) === (d.width ?? null)
}
