/** The arithmetic behind dragging a board's tiles (2026-12-12).
 *
 * THE OWNER ASKED FOR IT: "in alphaspace from yahoo, we can freely drag and
 * manage the Ui, can we do that here too?" This REVERSES two recorded calls —
 * the drag edit mode built and removed on 2026-09-01 ("the one you did before
 * drag looked better"), and "DRAG WAS TRIED AND REJECTED for this editor"
 * (2026-09-29) — on the owner's word, with the trade stated: nothing about
 * what is STORED changes. A drag ends in the same three calls the Customize
 * panel makes (move to a place, set a width, set a height), so saved boards,
 * views, shared links and the account sync are untouched, and the panel stays
 * for anyone who would rather pick.
 *
 * WHY SNAPPING AND NOT FREE PIXELS. A tile is 3–12 of twelve columns wide and
 * one of five named heights per screen band (lib/tileHeight). A drag picks the
 * nearest of those, so a board stays a composed board; free pixels would need
 * a new layout format and the conversion of everything already saved.
 *
 * Pure, so it is tested without a page: every number comes in as an argument.
 */

export const MIN_SPAN = 3
export const MAX_SPAN = 12
const COLUMNS = 12

export type Box = { left: number; top: number; width: number; height: number }
export type Placed = Box & { id: string }

/** One grid column's width, from the board's own box. `padding` is its inset
 * on each side and `gap` the gutter between columns. */
export function columnWidth(boardWidth: number, padding: number, gap: number): number {
  return (boardWidth - 2 * padding - (COLUMNS - 1) * gap) / COLUMNS
}

/** How wide `n` columns are, gutters between them included. */
export function spanWidth(n: number, colW: number, gap: number): number {
  return n * colW + (n - 1) * gap
}

/** How many columns a tile reaches when its right edge is at `x`. */
export function spanAt(x: number, tileLeft: number, colW: number, gap: number): number {
  const n = Math.round((x - tileLeft + gap) / (colW + gap))
  return Math.max(MIN_SPAN, Math.min(MAX_SPAN, n))
}

/** The columns a box already spans. */
export function spanOf(width: number, colW: number, gap: number): number {
  return spanAt(width, 0, colW, gap)
}

/** Which named height a tile reaches when its bottom edge is at `y`: the one
 * whose pixel size is nearest, never below the tile's own floor (the chart's
 * toolbar and range row have to fit). `px` maps a step to its pixels for the
 * screen band in use. */
export function stepAt(y: number, tileTop: number, px: Record<number, number>, floor = 0): number {
  const want = y - tileTop
  let best = -1
  let off = Infinity
  for (const k of Object.keys(px)) {
    const step = Number(k)
    if (step < floor) continue
    const d = Math.abs(px[step] - want)
    if (d < off) { off = d; best = step }
  }
  return best < 0 ? floor : best
}

export type Drop = {
  /** Where the tile ends up in the order, as `moveTo` takes it. */
  to: number
  /** The tile it lands beside and on which side, or null when nothing moves. */
  at: { id: string; side: "before" | "after"; axis: "x" | "y" } | null
}

const distance = (b: Box, x: number, y: number) => {
  const dx = Math.max(b.left - x, 0, x - (b.left + b.width))
  const dy = Math.max(b.top - y, 0, y - (b.top + b.height))
  return Math.hypot(dx, dy)
}

/** WHERE A DRAGGED TILE LANDS. `tiles` are in layout order, so a tile's place
 * in the array is its place in the order; one with no box (a panel that
 * rendered nothing) keeps its place there but cannot be pointed at.
 *
 * The tile under the pointer is the target, or the nearest one when the
 * pointer is in a gutter. Which side of it depends on its shape: a tile that
 * takes most of the row has nothing beside it, so the question is above or
 * below its middle; a narrower one has a neighbour, so it is left or right of
 * its middle. `to` is the index AFTER the dragged tile is taken out, which is
 * how `moveTo` reads it. */
export function dropAt(tiles: Placed[], dragId: string, x: number, y: number, boardWidth: number): Drop {
  const from = tiles.findIndex(t => t.id === dragId)
  const live = tiles.filter(t => t.width > 0 && t.height > 0)
  if (from < 0 || !live.length) return { to: Math.max(from, 0), at: null }
  let target = live.find(t => x >= t.left && x <= t.left + t.width && y >= t.top && y <= t.top + t.height)
  if (!target) {
    let off = Infinity
    for (const t of live) {
      const d = distance(t, x, y)
      if (d < off) { off = d; target = t }
    }
  }
  if (!target || target.id === dragId) return { to: from, at: null }
  const axis: "x" | "y" = target.width > 0.6 * boardWidth ? "y" : "x"
  const after = axis === "x" ? x > target.left + target.width / 2 : y > target.top + target.height / 2
  const j = tiles.findIndex(t => t.id === target!.id)
  const place = j + (after ? 1 : 0)
  const to = from < place ? place - 1 : place
  if (to === from) return { to: from, at: null }
  return { to, at: { id: target.id, side: after ? "after" : "before", axis } }
}
