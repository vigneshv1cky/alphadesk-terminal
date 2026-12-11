/** HOW A CHART'S HEIGHT IS SHARED BETWEEN THE PRICE AND THE PANES UNDER IT
 * (2026-12-11, the owner: "can we handle indicators a bit better? … a bit
 * more refined, smarter", after a chart with three oscillators on it).
 *
 * Every pane used to take a fixed box — 170px for a bounded oscillator, 120px
 * for a fitted one — and the price took what was left, down to a floor. On a
 * 611px chart, RSI, MACD and a stochastic together took 460px and left the
 * price 112px of candles: the three things added to explain the price had
 * squeezed it into a strip, where its own candles ran through the readout
 * and the legend printed over it.
 *
 * The price is what the chart is for, so it keeps at least HALF the canvas.
 * The panes share the other half in proportion to the boxes they would have
 * taken, each no shorter than PANE_FLOOR. Two things are taken as given,
 * because the reader asked for them outright: a pane whose edge was dragged
 * keeps the height it was dragged to, and a folded pane is its one legend
 * line. Only when the floors themselves do not fit does the canvas grow.
 *
 * Pure, and tested: the engine calls it on every render.
 */

/** The shortest a drawn pane may be: its legend line and enough plot under it
 * to read a slope. */
export const PANE_FLOOR = 64
/** A folded pane: the legend line and nothing else. */
export const PANE_FOLDED = 26
/** The part of the canvas the price keeps while the panes can still shrink. */
export const PRICE_SHARE = 0.5

export type PaneWant = {
  /** The box the pane takes with room to spare. */
  want: number
  /** A height the reader set by dragging the pane's edge. */
  pinned?: number
  /** Folded to its legend line. */
  folded?: boolean
}

export function sharePanes(
  /** The canvas the surface has to give: the price, the volume band, the time
   * axis and every pane. */
  total: number,
  /** The least the price area may be, whatever is stacked under it. */
  priceFloor: number,
  panes: PaneWant[],
): { price: number; heights: number[] } {
  const heights = panes.map(p => (p.folded ? PANE_FOLDED : p.pinned ?? 0))
  const free = panes.map((p, i) => (!p.folded && p.pinned == null ? i : -1)).filter(i => i >= 0)
  const given = heights.reduce((n, h) => n + h, 0)
  const wanted = free.reduce((n, i) => n + panes[i].want, 0)
  // What the free panes may take before the price drops under its share.
  const protectedPrice = Math.max(priceFloor, Math.round(total * PRICE_SHARE))
  const room = total - protectedPrice - given
  if (wanted <= room) {
    for (const i of free) heights[i] = panes[i].want
  } else {
    const scale = Math.max(0, room) / (wanted || 1)
    for (const i of free) heights[i] = Math.max(PANE_FLOOR, Math.floor(panes[i].want * scale))
  }
  const stacked = heights.reduce((n, h) => n + h, 0)
  return { price: Math.max(priceFloor, total - stacked), heights }
}
