import assert from "node:assert/strict"
import test from "node:test"
import {
  COLS, MIN_H, MIN_W, ROW, bottom, clampBox, fromRect, materialize, moveBox, readingOrder, resizeBox, rowsFor,
  hitsFixed, moveRect, resizeRect, settle, toRect, unitW, type Box,
} from "../boardFree.ts"

// The board at 1440: 1183.5px wide, 20px padding, 20px gutters.
const C = { width: 1183.5, pad: 20, gap: 20 }

test("forty-eight units are four times the twelve columns the grid always used", () => {
  // The twelve-column track and a six-column tile, as the CSS grid sizes them.
  const track = (C.width - 2 * C.pad - 11 * C.gap) / 12
  const six = 6 * track + 5 * C.gap
  const r = toRect({ x: 0, y: 0, w: 24, h: 41 }, C)
  assert.ok(Math.abs(r.width - six) < 1e-9, `${r.width} vs ${six}`)
  // The second half starts where the grid's seventh column does.
  const seventh = C.pad + 6 * (track + C.gap)
  assert.ok(Math.abs(toRect({ x: 24, y: 0, w: 24, h: 41 }, C).left - seventh) < 1e-9)
  // A full-width box fills the board between its paddings.
  assert.ok(Math.abs(toRect({ x: 0, y: 0, w: COLS, h: 20 }, C).width - (C.width - 2 * C.pad)) < 1e-9)
})

test("two boxes that touch are exactly one gutter apart, across and down", () => {
  const a = toRect({ x: 0, y: 0, w: 24, h: 41 }, C)
  const b = toRect({ x: 24, y: 0, w: 24, h: 41 }, C)
  const c = toRect({ x: 0, y: 41, w: 24, h: 41 }, C)
  assert.ok(Math.abs(b.left - (a.left + a.width) - C.gap) < 1e-9)
  assert.ok(Math.abs(c.top - (a.top + a.height) - C.gap) < 1e-9)
})

test("a box read back from its own rectangle is the box", () => {
  for (const b of [{ x: 0, y: 0, w: 24, h: 41 }, { x: 13, y: 7, w: 31, h: 58 }, { x: 36, y: 100, w: 12, h: 14 }]) {
    assert.deepEqual(fromRect(toRect(b, C), C), b)
  }
})

test("the grid's rectangles become boxes without moving, so the first drag changes nothing", () => {
  const track = (C.width - 2 * C.pad - 11 * C.gap) / 12
  // Two half-width tiles of 390px, then a full-width one 20px below.
  const rects = [
    { id: "a", rect: { left: C.pad, top: 0, width: 6 * track + 5 * C.gap, height: 390 } },
    { id: "b", rect: { left: C.pad + 6 * (track + C.gap), top: 0, width: 6 * track + 5 * C.gap, height: 390 } },
    { id: "c", rect: { left: C.pad, top: 410, width: C.width - 2 * C.pad, height: 390 } },
  ]
  const m = materialize(rects, C)
  assert.deepEqual(m.a, { x: 0, y: 0, w: 24, h: 41 })
  assert.deepEqual(m.b, { x: 24, y: 0, w: 24, h: 41 })
  assert.deepEqual(m.c, { x: 0, y: 41, w: 48, h: 41 })
  for (const { id, rect } of rects) {
    const back = toRect(m[id], C)
    assert.ok(Math.abs(back.width - rect.width) < 1 && Math.abs(back.left - rect.left) < 1 && Math.abs(back.height - rect.height) < 1)
  }
})

test("a tile that rendered nothing is put under the rest instead of being lost", () => {
  const m = materialize([
    { id: "a", rect: { left: C.pad, top: 0, width: 500, height: 390 } },
    { id: "gone", rect: null },
  ], C)
  assert.equal(m.gone.x, 0)
  assert.ok(m.gone.y >= m.a.y + m.a.h)
})

test("a box is held inside the board, at least a minimum size, never above the top", () => {
  assert.deepEqual(clampBox({ x: -5, y: -3, w: 4, h: 2 }), { x: 0, y: 0, w: MIN_W, h: MIN_H })
  assert.deepEqual(clampBox({ x: 60, y: 5, w: 20, h: 30 }), { x: COLS - 20, y: 5, w: 20, h: 30 })
  assert.deepEqual(clampBox({ x: 0, y: 0, w: 99, h: 30 }), { x: 0, y: 0, w: COLS, h: 30 })
  assert.equal(clampBox({ x: 0, y: 0, w: 20, h: 10 }, 40).h, 40)
})

test("moving keeps the size and stops at the board's edges", () => {
  const b: Box = { x: 10, y: 10, w: 20, h: 30 }
  assert.deepEqual(moveBox(b, 5, 7), { x: 15, y: 17, w: 20, h: 30 })
  assert.equal(moveBox(b, 999, 0).x, COLS - 20)
  assert.equal(moveBox(b, -999, -999).x, 0)
  assert.equal(moveBox(b, -999, -999).y, 0)
})

test("each edge moves only itself, and the opposite edge stays put", () => {
  const b: Box = { x: 10, y: 20, w: 20, h: 30 }
  assert.deepEqual(resizeBox(b, "e", 6, 0), { x: 10, y: 20, w: 26, h: 30 })
  assert.deepEqual(resizeBox(b, "w", -4, 0), { x: 6, y: 20, w: 24, h: 30 })
  assert.deepEqual(resizeBox(b, "s", 0, 9), { x: 10, y: 20, w: 20, h: 39 })
  assert.deepEqual(resizeBox(b, "n", 0, -8), { x: 10, y: 12, w: 20, h: 38 })
  assert.deepEqual(resizeBox(b, "nw", -3, -5), { x: 7, y: 15, w: 23, h: 35 })
  assert.deepEqual(resizeBox(b, "se", 2, 2), { x: 10, y: 20, w: 22, h: 32 })
})

test("an edge cannot cross the other, run off the board or go above the top", () => {
  const b: Box = { x: 10, y: 20, w: 20, h: 30 }
  assert.deepEqual(resizeBox(b, "e", -99, 0), { x: 10, y: 20, w: MIN_W, h: 30 })
  assert.deepEqual(resizeBox(b, "w", 99, 0), { x: 30 - MIN_W, y: 20, w: MIN_W, h: 30 })
  assert.equal(resizeBox(b, "e", 99, 0).w, COLS - 10)
  assert.equal(resizeBox(b, "w", -99, 0).x, 0)
  assert.equal(resizeBox(b, "n", 0, -99).y, 0)
  assert.equal(resizeBox(b, "s", 0, -99).h, MIN_H)
  assert.deepEqual(resizeBox(b, "n", 0, 99), { x: 10, y: 50 - MIN_H, w: 20, h: MIN_H })
  assert.equal(resizeBox(b, "s", 0, -99, 40).h, 40)            // a tile's own floor holds
})

test("a tile in the way is pushed below the one being placed, and the push cascades", () => {
  const boxes = {
    a: { x: 0, y: 0, w: 24, h: 40 },
    b: { x: 0, y: 40, w: 24, h: 40 },     // under a
    c: { x: 0, y: 80, w: 24, h: 40 },     // under b
    d: { x: 30, y: 0, w: 18, h: 40 },     // beside, clear of everything
  }
  // "a" is pulled taller, down into b: b gives way, and c with it.
  const out = settle({ ...boxes, a: { ...boxes.a, h: 55 } }, ["a", "b", "c", "d"], "a")
  assert.deepEqual(out.a, { x: 0, y: 0, w: 24, h: 55 })
  assert.equal(out.b.y, 55)
  assert.equal(out.c.y, 95)
  assert.deepEqual(out.d, boxes.d)
})

test("nothing moves up: space left behind stays empty", () => {
  const boxes = { a: { x: 0, y: 0, w: 24, h: 20 }, b: { x: 0, y: 60, w: 24, h: 20 } }
  assert.deepEqual(settle(boxes, ["a", "b"]), boxes)
})

test("a tile dropped on another leaves the one it landed on below it, whatever the order", () => {
  const boxes = { a: { x: 0, y: 0, w: 24, h: 40 }, b: { x: 12, y: 10, w: 24, h: 40 } }
  const out = settle(boxes, ["a", "b"], "b")
  assert.deepEqual(out.b, boxes.b)                 // the placed one is where it was put
  assert.equal(out.a.y, 50)                        // the one in its way is below it
})

test("settled boxes never overlap, over many random boards", () => {
  let seed = 7
  const rnd = (n: number) => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed % n }
  for (let round = 0; round < 300; round++) {
    const ids = Array.from({ length: 2 + rnd(9) }, (_, i) => `t${i}`)
    const boxes: Record<string, Box> = {}
    for (const id of ids) boxes[id] = clampBox({ x: rnd(48), y: rnd(120), w: 12 + rnd(37), h: 14 + rnd(60) })
    const pinned = ids[rnd(ids.length)]
    const out = settle(boxes, ids, pinned)
    assert.deepEqual(out[pinned], boxes[pinned])
    for (const a of ids) for (const b of ids) {
      if (a >= b) continue
      const A = out[a], B = out[b]
      const hit = A.x < B.x + B.w && B.x < A.x + A.w && A.y < B.y + B.h && B.y < A.y + A.h
      assert.ok(!hit, `round ${round}: ${a} ${JSON.stringify(A)} overlaps ${b} ${JSON.stringify(B)}`)
    }
    for (const id of ids) {                         // only a collision moves a tile, and only down
      assert.equal(out[id].x, boxes[id].x)
      assert.ok(out[id].y >= boxes[id].y)
    }
  }
})

test("the bottom is the row under the lowest tile, and a narrow screen reads top to bottom", () => {
  const boxes = { a: { x: 24, y: 0, w: 24, h: 40 }, b: { x: 0, y: 0, w: 24, h: 30 }, c: { x: 0, y: 50, w: 48, h: 20 } }
  assert.equal(bottom(boxes), 70)
  assert.deepEqual(readingOrder(["a", "b", "c"], boxes), ["b", "a", "c"])
})

test("a tile's pixel height becomes the rows that hold it, never under the minimum", () => {
  assert.equal(rowsFor(390, 20), 41)
  assert.equal(rowsFor(50, 20), MIN_H)
  assert.equal(ROW, 10)
  assert.ok(unitW(C) > 20 && unitW(C) < 30)
})

test("a locked tile is never moved, and what is pushed goes below it", () => {
  // b is locked under the pinned a's new place; c sits under b's column.
  const boxes = {
    a: { x: 0, y: 0, w: 24, h: 30 },
    b: { x: 0, y: 30, w: 24, h: 30 },   // locked
    c: { x: 0, y: 60, w: 24, h: 20 },
  }
  // a is pulled taller, down onto b's place: a is not allowed there (the board
  // refuses it with hitsFixed), so the tile in the hand stays above b.
  assert.equal(hitsFixed({ x: 0, y: 0, w: 24, h: 40 }, "a", boxes, ["b"]), true)
  assert.equal(hitsFixed({ x: 0, y: 0, w: 24, h: 30 }, "a", boxes, ["b"]), false)
  // d, dropped beside, collides with c only: c is pushed below the lowest thing in its way.
  const out = settle({ ...boxes, d: { x: 12, y: 55, w: 24, h: 20 } }, ["a", "b", "c", "d"], "d", ["b"])
  assert.deepEqual(out.b, boxes.b)
  assert.ok(out.c.y >= out.d.y + out.d.h)
})

test("a pushed tile skips over a locked one in its way", () => {
  const boxes = {
    pin: { x: 0, y: 0, w: 24, h: 30 },
    lockd: { x: 0, y: 30, w: 24, h: 30 },
    mover: { x: 0, y: 10, w: 24, h: 20 },    // pushed by pin, lands on the locked tile, then below it
  }
  const out = settle(boxes, ["pin", "lockd", "mover"], "pin", ["lockd"])
  assert.deepEqual(out.lockd, boxes.lockd)
  assert.equal(out.mover.y, 60)
})

test("settled boxes with locked tiles never overlap, over many random boards", () => {
  let seed = 7
  const rnd = (n: number) => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed % n }
  for (let round = 0; round < 300; round++) {
    const ids = ["a", "b", "c", "d", "e", "f"]
    const boxes: Record<string, Box> = {}
    // a valid board first: settle with nothing pinned
    const raw: Record<string, Box> = {}
    for (const id of ids) raw[id] = clampBox({ x: rnd(48), y: rnd(120), w: 12 + rnd(37), h: 14 + rnd(60) })
    Object.assign(boxes, settle(raw, ids))
    const fixed = ids.filter(() => rnd(3) === 0)
    const pinned = ids.filter(i => !fixed.includes(i))[0]
    if (!pinned) continue
    // the hand moves the pinned tile somewhere that does not touch a locked one
    const hand = clampBox({ ...boxes[pinned], x: rnd(48), y: rnd(120) })
    if (hitsFixed(hand, pinned, boxes, fixed)) continue
    const out = settle({ ...boxes, [pinned]: hand }, ids, pinned, fixed)
    for (const f of fixed) assert.deepEqual(out[f], boxes[f], `round ${round}: locked ${f} moved`)
    assert.deepEqual(out[pinned], hand)
    for (const a of ids) for (const b of ids) {
      if (a >= b) continue
      const A = out[a], B = out[b]
      assert.ok(!(A.x < B.x + B.w && B.x < A.x + A.w && A.y < B.y + B.h && B.y < A.y + A.h), `round ${round}: ${a} overlaps ${b}`)
    }
  }
})

test("a board with a wider left inset keeps its tiles inside it, and a symmetric one is unchanged", () => {
  const sym = { width: 1184, pad: 20, gap: 20 }
  const wide = { width: 1184, pad: 44, padRight: 20, gap: 20 }
  assert.equal(unitW(sym), (1184 - 40 + 20) / 48)
  assert.equal(unitW(wide), (1184 - 64 + 20) / 48)
  const full = toRect({ x: 0, y: 0, w: 48, h: 20 }, wide)
  assert.equal(full.left, 44)
  assert.ok(Math.abs(full.left + full.width - (1184 - 20)) < 1e-9, "the last column ends at the right inset")
  // a rectangle read back from the page gives the box it came from
  const b = { x: 5, y: 9, w: 17, h: 22 }
  assert.deepEqual(fromRect(toRect(b, wide), wide), b)
})

const BOARD = { width: 1184, pad: 44, padRight: 20, gap: 20, padTop: 0 }

test("the tile in the hand follows the pointer to the pixel, not to the grid", () => {
  const start = { left: 300, top: 200, width: 500, height: 400 }
  assert.deepEqual(moveRect(start, 7, 3, BOARD), { left: 307, top: 203, width: 500, height: 400 })
  // a pull of 7px on the foot is 7px, where the box would only move in rows of 10
  assert.equal(resizeRect(start, "s", 0, 7, BOARD, 130).height, 407)
  assert.equal(resizeRect(start, "e", 13, 0, BOARD, 130).width, 513)
})

test("a pulled edge moves and the opposite one stays, with no corner dragging the other", () => {
  const start = { left: 300, top: 200, width: 500, height: 400 }
  const w = resizeRect(start, "w", -40, 0, BOARD, 130)
  assert.equal(w.left + w.width, 800)
  assert.equal(w.top, 200); assert.equal(w.height, 400)
  const n = resizeRect(start, "n", 0, -25, BOARD, 130)
  assert.equal(n.top + n.height, 600)
  assert.equal(n.left, 300); assert.equal(n.width, 500)
  const se = resizeRect(start, "se", 30, 50, BOARD, 130)
  assert.deepEqual([se.left, se.top, se.width, se.height], [300, 200, 530, 450])
})

test("the tile in the hand stays on the board and above its minimum", () => {
  const start = { left: 300, top: 200, width: 500, height: 400 }
  const far = moveRect(start, 5000, -5000, BOARD)
  assert.equal(far.left + far.width, 1184 - 20)
  assert.equal(far.top, 0)
  assert.equal(moveRect(start, -5000, 0, BOARD).left, 44)
  const small = resizeRect(start, "se", -5000, -5000, BOARD, 130)
  assert.ok(small.width >= 12 * unitW(BOARD) - BOARD.gap - 1)
  assert.equal(small.height, 130)
  assert.equal(resizeRect(start, "e", 5000, 0, BOARD, 130).left + resizeRect(start, "e", 5000, 0, BOARD, 130).width, 1184 - 20)
})
