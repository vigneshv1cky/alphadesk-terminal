import { test } from "node:test"
import assert from "node:assert/strict"
import { PANE_FLOOR, PANE_FOLDED, sharePanes } from "../paneShare.ts"

const sum = (a: number[]) => a.reduce((n, h) => n + h, 0)

test("no panes: the price has the whole canvas", () => {
  assert.deepEqual(sharePanes(611, 160, []), { price: 611, heights: [] })
})

test("a pane that fits takes the box it wants", () => {
  const r = sharePanes(611, 160, [{ want: 170 }])
  assert.deepEqual(r, { price: 441, heights: [170] })
})

test("three oscillators on a 611px chart: the price keeps half, the panes share the rest in proportion", () => {
  // The case that prompted this: 170 + 120 + 170 used to leave the price 160.
  const r = sharePanes(611, 160, [{ want: 170 }, { want: 120 }, { want: 170 }])
  assert.ok(r.price >= 305, `price ${r.price}`)
  assert.equal(r.price + sum(r.heights), 611, "the canvas does not grow")
  assert.equal(r.heights[0], r.heights[2], "equal wants, equal boxes")
  assert.ok(r.heights[1] < r.heights[0], "the fitted pane stays the smaller one")
  for (const h of r.heights) assert.ok(h >= PANE_FLOOR)
})

test("a dragged pane keeps the height it was dragged to; the others give way", () => {
  const r = sharePanes(611, 160, [{ want: 170, pinned: 300 }, { want: 170 }])
  assert.equal(r.heights[0], 300)
  assert.equal(r.heights[1], PANE_FLOOR)
  assert.equal(r.price, 611 - 300 - PANE_FLOOR)
})

test("a folded pane is its legend line, whatever it wanted or was dragged to", () => {
  const r = sharePanes(611, 160, [{ want: 170, folded: true }, { want: 120, pinned: 200, folded: true }])
  assert.deepEqual(r.heights, [PANE_FOLDED, PANE_FOLDED])
  assert.equal(r.price, 611 - 2 * PANE_FOLDED)
})

test("more panes than the half holds: each at the floor, and only then does the canvas grow", () => {
  const panes = Array.from({ length: 6 }, () => ({ want: 170 }))
  const r = sharePanes(400, 160, panes)
  assert.deepEqual(r.heights, panes.map(() => PANE_FLOOR))
  assert.equal(r.price, 160, "the price is at its floor, never under it")
  assert.ok(r.price + sum(r.heights) > 400)
})

test("a tile's floor is higher than half of a short tile, and it is the floor that holds", () => {
  // The board's chart tile never draws its price area under 260px.
  const r = sharePanes(385, 260, [{ want: 170 }])
  assert.equal(r.price, 260)
  assert.equal(r.heights[0], 125)
})

test("the price never drops under its floor, even with nothing to spare", () => {
  const r = sharePanes(260, 260, [{ want: 170 }, { want: 120 }])
  assert.equal(r.price, 260)
  assert.deepEqual(r.heights, [PANE_FLOOR, PANE_FLOOR])
})
