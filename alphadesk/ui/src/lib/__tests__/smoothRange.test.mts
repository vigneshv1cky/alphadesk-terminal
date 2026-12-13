import assert from "node:assert/strict"
import test from "node:test"
import { easeRange, settleRange } from "../smoothRange.ts"

test("each step moves both ends part of the way and never past the target", () => {
  let cur = { min: 100, max: 120 }
  const target = { min: 90, max: 140 }
  let last = Math.abs(cur.max - target.max)
  for (let i = 0; i < 6; i++) {
    cur = easeRange(cur, target, 0.32)
    const gap = Math.abs(cur.max - target.max)
    assert.ok(gap < last || gap === 0, "closer each step")
    assert.ok(cur.max <= target.max && cur.min >= target.min, "never overshoots")
    last = gap
  }
})

test("it lands exactly on the target within a few dozen frames", () => {
  let cur = { min: 0, max: 10 }
  const target = { min: 50, max: 500 }
  let frames = 0
  while (cur !== target && frames < 200) { cur = easeRange(cur, target, 0.32); frames++ }
  assert.equal(cur, target)
  assert.ok(frames < 40, `took ${frames} frames`)
})

test("a target already reached is returned as it is, and bad numbers snap", () => {
  const t = { min: 1, max: 2 }
  assert.equal(easeRange({ min: 1.00001, max: 2.00001 }, t, 0.32), t)
  assert.equal(easeRange({ min: NaN, max: 2 }, t, 0.32), t)
  assert.equal(easeRange({ min: 1, max: 2 }, { min: -Infinity, max: 3 }, 0.32).max, 3)
})

test("the axis grows at once to hold what is on screen", () => {
  const got = settleRange({ min: 100, max: 120 }, { min: 95, max: 130 })
  assert.deepEqual(got, { min: 95, max: 130 })
})

test("a small change in what is on screen leaves the axis where it is", () => {
  const held = { min: 100, max: 120 }
  assert.deepEqual(settleRange(held, { min: 102, max: 118 }), held)      // slightly less to show: no squeeze
  assert.deepEqual(settleRange(held, { min: 101, max: 121 }), { min: 100, max: 121 })   // a little more: grows only as needed
})

test("the axis shrinks only when the old range has become much larger than needed", () => {
  const held = { min: 0, max: 100 }
  const target = { min: 40, max: 55 }
  assert.deepEqual(settleRange(held, target), target)
  assert.deepEqual(settleRange(held, { min: 20, max: 95 }), held)       // 75 of 100 is still near enough
  assert.deepEqual(settleRange(held, { min: 20, max: 90 }), { min: 20, max: 90 })   // 70 of 100 is not
})

test("a flat or broken target is taken as it is", () => {
  assert.deepEqual(settleRange({ min: 1, max: 2 }, { min: 5, max: 5 }), { min: 5, max: 5 })
  assert.deepEqual(settleRange({ min: NaN, max: 2 }, { min: 1, max: 3 }), { min: 1, max: 3 })
})

test("the axis does not move for a tick that stays inside it (2026-12-07)", () => {
  // The live last bar sits at the fit's edge, so every new extreme used to grow
  // the range by a sliver and the whole plot bobbed a few pixels twice a second.
  const held = { min: 660, max: 690 }
  const span = held.max - held.min
  // ticks that break the old extreme by less than the slack: the axis holds
  assert.deepEqual(settleRange(held, { min: 660, max: 690 + span * 0.02 }), held)
  assert.deepEqual(settleRange(held, { min: 660 - span * 0.02, max: 690 }), held)
  // a real break grows the axis, keeping the other end where it is
  assert.deepEqual(settleRange(held, { min: 660, max: 700 }), { min: 660, max: 700 })
  assert.deepEqual(settleRange(held, { min: 640, max: 690 }), { min: 640, max: 690 })
})

test("a sequence of small ticks leaves the axis exactly where it started", () => {
  let held = { min: 100, max: 120 }
  const start = { ...held }
  for (let i = 1; i <= 12; i++) {
    // the live price wandering inside the slack above the old high
    held = settleRange(held, { min: 100, max: 120 + i * 0.04 })
  }
  assert.deepEqual(held, start)
})

test("moving to a distant price level settles to the new range instead of stranding at the union (2026-12-13)", () => {
  // NVDA Oct ($170-$243) -> Dec ($120-$147): taking the union [120, 243]
  // squashed the visible candles into the bottom 15% of the plot.
  const got = settleRange({ min: 170, max: 243 }, { min: 120, max: 147 })
  assert.deepEqual(got, { min: 120, max: 147 })
})
