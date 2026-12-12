import assert from "node:assert/strict"
import test from "node:test"
import { columnWidth, dropAt, spanAt, spanOf, spanWidth, stepAt, type Placed } from "../boardDrag.ts"

// The board at 1440: 872px wide, 20px padding, 20px gutters.
const GAP = 20
const COL = columnWidth(872, 20, GAP)

test("a column is the board less its padding and eleven gutters, over twelve", () => {
  assert.ok(Math.abs(COL - (872 - 40 - 220) / 12) < 1e-9)
  assert.ok(Math.abs(spanWidth(12, COL, GAP) - 832) < 1e-9)
  assert.ok(Math.abs(spanWidth(1, COL, GAP) - COL) < 1e-9)
})

test("a right edge at a column's end gives that many columns, clamped to 3 to 12", () => {
  const left = 20
  for (const n of [3, 4, 6, 8, 12]) {
    assert.equal(spanAt(left + spanWidth(n, COL, GAP), left, COL, GAP), n)
  }
  assert.equal(spanAt(left + 5, left, COL, GAP), 3)          // dragged past the left
  assert.equal(spanAt(left + 5000, left, COL, GAP), 12)      // dragged past the right
})

test("an edge between two columns takes the nearer one", () => {
  const left = 20
  const six = left + spanWidth(6, COL, GAP)
  assert.equal(spanAt(six + (COL + GAP) * 0.4, left, COL, GAP), 6)
  assert.equal(spanAt(six + (COL + GAP) * 0.6, left, COL, GAP), 7)
})

test("a box's own width reads back as its columns", () => {
  for (const n of [3, 5, 9, 12]) assert.equal(spanOf(spanWidth(n, COL, GAP), COL, GAP), n)
})

const PX = { 0: 240, 1: 350, 2: 520, 3: 680, 4: 780 }

test("a bottom edge picks the named height nearest to it", () => {
  assert.equal(stepAt(100 + 240, 100, PX), 0)
  assert.equal(stepAt(100 + 300, 100, PX), 1)          // 300 is nearer 350 than 240
  assert.equal(stepAt(100 + 600, 100, PX), 2)
  assert.equal(stepAt(100 + 2000, 100, PX), 4)
  assert.equal(stepAt(100 - 50, 100, PX), 0)
})

test("a height never goes below the tile's own floor", () => {
  assert.equal(stepAt(100 + 240, 100, PX, 2), 2)       // the chart refuses XS and S
  assert.equal(stepAt(100 + 700, 100, PX, 2), 3)
})

// Two half-width tiles above a full-width one, then another half-width tile.
const BOARD = 872
const tiles: Placed[] = [
  { id: "a", left: 20, top: 20, width: 406, height: 300 },
  { id: "b", left: 446, top: 20, width: 406, height: 300 },
  { id: "c", left: 20, top: 340, width: 832, height: 300 },
  { id: "d", left: 20, top: 660, width: 406, height: 300 },
]

test("dropping on the right half of a narrow tile lands after it", () => {
  // Drag "d" onto the right half of "a": it goes between "a" and "b".
  const drop = dropAt(tiles, "d", 380, 100, BOARD)
  assert.deepEqual(drop, { to: 1, at: { id: "a", side: "after", axis: "x" } })
})

test("dropping on the left half of a narrow tile lands before it", () => {
  const drop = dropAt(tiles, "d", 60, 100, BOARD)
  assert.deepEqual(drop, { to: 0, at: { id: "a", side: "before", axis: "x" } })
})

test("a tile that takes the whole row is split top and bottom, not left and right", () => {
  const above = dropAt(tiles, "a", 100, 360, BOARD)
  assert.deepEqual(above, { to: 1, at: { id: "c", side: "before", axis: "y" } })
  const below = dropAt(tiles, "a", 100, 620, BOARD)
  assert.deepEqual(below, { to: 2, at: { id: "c", side: "after", axis: "y" } })
})

test("moving down accounts for the tile being taken out first", () => {
  // "a" dropped after "c": the order a b c d becomes b c a d, so a ends at 2.
  const drop = dropAt(tiles, "a", 100, 620, BOARD)
  assert.equal(drop.to, 2)
})

test("a pointer in a gutter uses the nearest tile", () => {
  // x=436 is in the gutter between "a" and "b", level with both.
  const drop = dropAt(tiles, "d", 434, 100, BOARD)
  assert.equal(drop.at?.id, "a")
  assert.equal(drop.at?.side, "after")
})

test("dropping on itself, or where it already is, moves nothing", () => {
  assert.deepEqual(dropAt(tiles, "b", 600, 100, BOARD), { to: 1, at: null })
  // "b" dropped just after "a" is where it already is.
  assert.deepEqual(dropAt(tiles, "b", 380, 100, BOARD), { to: 1, at: null })
})

test("a tile that rendered nothing keeps its place in the order", () => {
  const withGap: Placed[] = [
    tiles[0],
    { id: "x", left: 0, top: 0, width: 0, height: 0 },
    tiles[1],
  ]
  // Drag "b" (index 2) to before "a": it ends at 0, and the empty one is pushed along.
  assert.deepEqual(dropAt(withGap, "b", 60, 100, BOARD), { to: 0, at: { id: "a", side: "before", axis: "x" } })
  // Drag "a" to after "b": index 2 in the order after taking "a" out is 1 + ... = 2 places on.
  assert.equal(dropAt(withGap, "a", 800, 100, BOARD).to, 2)
})

test("an unknown tile or an empty board is a no-op", () => {
  assert.equal(dropAt(tiles, "zzz", 100, 100, BOARD).at, null)
  assert.equal(dropAt([], "a", 100, 100, BOARD).at, null)
})
