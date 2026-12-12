/** A BOARD ARRANGED FREELY (2026-12-12).
 *
 * THE OWNER SHOWED IT: a screen recording of Yahoo's AlphaSpace, where a panel
 * is dragged to any spot on the canvas, pulled out from any of its edges to
 * any size, and the panels in its way move aside — "we should be able to what
 * I did here to customize". The first answer here snapped to twelve columns
 * and five named heights and could only reorder; that is not what was asked.
 *
 * THE MODEL. A tile is a box on a fine grid: `x` and `w` count 48ths of the
 * board's width, `y` and `h` count ROW pixels down from its top. Forty-eight
 * because twelve columns were four of these each, so a board that has always
 * been laid out in twelfths converts WITHOUT MOVING A PIXEL: a tile of six
 * columns is w = 24, and the formulas below give it the same width the grid
 * did. Fine enough to feel free, coarse enough that two tiles dragged to
 * "the same place" really are.
 *
 * WHAT SPACES THEM. Adjacent boxes are `gap` apart whatever their size,
 * because a box's drawn width is w units less one gap (and its height h rows
 * less one gap). That is how a free board keeps the 20px between panels the
 * twelve-column grid always had.
 *
 * NO GRAVITY. A tile stays where it was put; empty space stays empty, as in
 * the recording. Only a collision moves anything, and then it is the OTHER
 * tile that gives way — pushed down below the one in its path, in order.
 *
 * Everything here is pure, and takes every measure as an argument.
 */

export const COLS = 48
export const ROW = 10
export const MIN_W = 12
export const MIN_H = 14
/** The gutter between tiles when nothing has measured one: what index.css
 * gives the board. */
export const GUTTER = 20

export type Box = { x: number; y: number; w: number; h: number }
export type Rect = { left: number; top: number; width: number; height: number }
/** The board's measure, in pixels: its width, the inset on each side, the
 * gutter between tiles and the space above the first row. */
export type Canvas = { width: number; pad: number; gap: number; padTop?: number; padRight?: number }

/** One column unit, in pixels. */
export function unitW(c: Canvas): number {
  // The inset on the right is the left one unless the board says otherwise
  // (2026-12-12: the left is wider, to give the views bar room).
  return (c.width - c.pad - (c.padRight ?? c.pad) + c.gap) / COLS
}

/** A box as a rectangle on the page, relative to the board's own corner. */
export function toRect(b: Box, c: Canvas): Rect {
  const u = unitW(c)
  return { left: c.pad + b.x * u, top: (c.padTop ?? 0) + b.y * ROW, width: b.w * u - c.gap, height: b.h * ROW - c.gap }
}

/** WHERE THE HAND HAS A TILE, TO THE PIXEL (2026-12-12, the owner: "app jitter
 * a bit when resizing"). The box a tile will settle in is on a grid, so a tile
 * drawn AT that box moved in jumps of a row (10px) or a column (about 24px)
 * and trailed the pointer by up to a step, which reads as jitter. While the
 * hand is down the tile is drawn here instead, exactly where the pointer has
 * taken it, and the box is shown only as the place it will land. */
function inner(c: Canvas) {
  return { left: c.pad, right: c.width - (c.padRight ?? c.pad), top: c.padTop ?? 0 }
}

export function moveRect(start: Rect, dx: number, dy: number, c: Canvas): Rect {
  const b = inner(c)
  const left = Math.max(b.left, Math.min(b.right - start.width, start.left + dx))
  const top = Math.max(b.top, start.top + dy)
  return { left: Math.round(left), top: Math.round(top), width: start.width, height: start.height }
}

/** Pull `edge` (n, s, e, w or a corner) by (dx, dy) pixels. The opposite edges
 * stay; a tile cannot be pulled narrower than MIN_W units, shorter than
 * `minHeight` pixels, past the board's sides or above its top. */
export function resizeRect(start: Rect, edge: string, dx: number, dy: number, c: Canvas, minHeight: number): Rect {
  const b = inner(c)
  const minW = MIN_W * unitW(c) - c.gap
  let left = start.left, right = start.left + start.width
  let top = start.top, bottom = start.top + start.height
  if (edge.includes("e")) right = Math.max(left + minW, Math.min(b.right, right + dx))
  if (edge.includes("w")) left = Math.max(b.left, Math.min(right - minW, left + dx))
  if (edge.includes("s")) bottom = Math.max(top + minHeight, bottom + dy)
  if (edge.includes("n")) top = Math.max(b.top, Math.min(bottom - minHeight, top + dy))
  return { left: Math.round(left), top: Math.round(top), width: Math.round(right) - Math.round(left), height: Math.round(bottom) - Math.round(top) }
}

/** The nearest box to a measured rectangle: what a tile laid out by the grid
 * becomes when it is first picked up. */
export function fromRect(r: Rect, c: Canvas): Box {
  const u = unitW(c)
  return {
    x: Math.round((r.left - c.pad) / u),
    y: Math.round((r.top - (c.padTop ?? 0)) / ROW),
    w: Math.round((r.width + c.gap) / u),
    h: Math.round((r.height + c.gap) / ROW),
  }
}

/** How tall the least a tile may be is, in rows: its own floor (the chart
 * needs room for its toolbar), never under MIN_H. `px` is the tile's height
 * in pixels. */
export function rowsFor(px: number, gap: number): number {
  return Math.max(MIN_H, Math.ceil((px + gap) / ROW))
}

/** A box held to the board: at least MIN_W wide, inside the 48 columns, at
 * least `minH` tall, never above the top. */
export function clampBox(b: Box, minH = MIN_H): Box {
  const w = Math.max(MIN_W, Math.min(COLS, Math.round(b.w)))
  return {
    x: Math.max(0, Math.min(COLS - w, Math.round(b.x))),
    y: Math.max(0, Math.round(b.y)),
    w,
    h: Math.max(minH, Math.round(b.h)),
  }
}

export function moveBox(start: Box, dx: number, dy: number, minH = MIN_H): Box {
  return clampBox({ ...start, x: start.x + dx, y: start.y + dy }, minH)
}

/** Pull `edge` of a box by (dx, dy) units. The edge is any of "n", "s", "e",
 * "w", or a corner, "ne" and so on; the opposite edges stay where they are.
 * A box cannot be pulled narrower than MIN_W, shorter than `minH`, off the
 * board's sides or above its top. */
export function resizeBox(start: Box, edge: string, dx: number, dy: number, minH = MIN_H): Box {
  let { x, y, w, h } = start
  if (edge.includes("e")) w = Math.max(MIN_W, Math.min(COLS - x, start.w + dx))
  if (edge.includes("w")) {
    const right = start.x + start.w
    x = Math.max(0, Math.min(right - MIN_W, start.x + dx))
    w = right - x
  }
  if (edge.includes("s")) h = Math.max(minH, start.h + dy)
  if (edge.includes("n")) {
    const bottom = start.y + start.h
    y = Math.max(0, Math.min(bottom - minH, start.y + dy))
    h = bottom - y
  }
  return { x, y, w, h }
}

const overlaps = (a: Box, b: Box) =>
  a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h

/** NO TWO BOXES SHARE A CELL. `pinned` is the tile being moved or resized: it
 * stays exactly where it was put. Every other tile, taken top to bottom, that
 * would sit on one already settled is pushed down to just below the lowest
 * thing in its way, and the push cascades because the tiles under it are
 * taken in the same order. Tiles that were clear are untouched, and nothing
 * moves up. */
export function settle(
  boxes: Record<string, Box>, order: string[], pinned: string | null = null, fixed: Iterable<string> = [],
): Record<string, Box> {
  const out: Record<string, Box> = { ...boxes }
  // LOCKED TILES ARE SETTLED FIRST AND NEVER MOVE (2026-12-12, "individual
  // locks"): everything else is pushed round them, below the lowest of them in
  // its way, exactly as it is pushed below any other settled tile.
  const stay = new Set([...fixed].filter(id => out[id] && id !== pinned))
  const done: string[] = [...stay]
  if (pinned && out[pinned]) done.push(pinned)
  const rest = order
    .filter(id => id !== pinned && !stay.has(id) && out[id])
    .sort((a, b) => out[a].y - out[b].y || out[a].x - out[b].x)
  for (const id of rest) {
    const b = { ...out[id] }
    for (;;) {
      let lowest: Box | null = null
      for (const other of done) {
        const o = out[other]
        if (overlaps(b, o) && (!lowest || o.y + o.h > lowest.y + lowest.h)) lowest = o
      }
      if (!lowest) break
      b.y = lowest.y + lowest.h
    }
    out[id] = b
    done.push(id)
  }
  return out
}

/** Whether `box`, standing for tile `id`, would sit on a locked tile. A locked
 * tile is an obstacle to the tile in the hand, not something it can push. */
export function hitsFixed(box: Box, id: string, boxes: Record<string, Box>, fixed: Iterable<string>): boolean {
  for (const f of fixed) if (f !== id && boxes[f] && overlaps(box, boxes[f])) return true
  return false
}

/** The row just under the lowest tile. */
export function bottom(boxes: Record<string, Box>): number {
  let m = 0
  for (const b of Object.values(boxes)) m = Math.max(m, b.y + b.h)
  return m
}

/** Tiles in reading order, top to bottom and then left to right: the order a
 * narrow screen, which has one column, lists a free board in. */
export function readingOrder(ids: string[], boxes: Record<string, Box>): string[] {
  return [...ids].sort((a, b) => {
    const A = boxes[a], B = boxes[b]
    if (!A || !B) return A ? -1 : B ? 1 : 0
    return A.y - B.y || A.x - B.x
  })
}

/** A grid-laid-out board, picked up: each tile's measured rectangle becomes a
 * box, and a tile with none (it rendered nothing) goes under the rest at half
 * the board's width. Then anything the rounding put on top of its neighbour
 * is pushed down, in order. */
export function materialize(
  placed: { id: string; rect: Rect | null }[], c: Canvas, minHs: Record<string, number> = {},
): Record<string, Box> {
  const boxes: Record<string, Box> = {}
  const order: string[] = []
  for (const { id, rect } of placed) {
    order.push(id)
    if (rect && rect.width > 0 && rect.height > 0) {
      boxes[id] = clampBox(fromRect(rect, c), minHs[id] ?? MIN_H)
    }
  }
  let next = bottom(boxes)
  for (const { id } of placed) {
    if (boxes[id]) continue
    boxes[id] = { x: 0, y: next, w: COLS / 2, h: minHs[id] ?? 40 }
    next += boxes[id].h
  }
  return settle(boxes, order)
}
