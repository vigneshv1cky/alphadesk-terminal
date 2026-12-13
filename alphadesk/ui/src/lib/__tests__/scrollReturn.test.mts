import assert from "node:assert/strict"
import test from "node:test"
import { createScrollMemory, rememberScroll, syncResetKey, transitionScroll } from "../scrollReturn.ts"

test("opening a story scrolls to top and returning restores the saved offset", () => {
  const mem = createScrollMemory("NVDA")
  rememberScroll(mem, 1240)
  assert.equal(transitionScroll(mem, false, true), 0)
  assert.equal(transitionScroll(mem, true, true), null)
  assert.equal(transitionScroll(mem, true, false), 1240)
  // Consumed once, so a later transition without remembering does not jump.
  assert.equal(transitionScroll(mem, true, false), null)
})

test("returning from a story opened without remembering leaves scroll alone", () => {
  const mem = createScrollMemory("all")
  assert.equal(transitionScroll(mem, true, false), null)
})

test("switching the list scope or filter drops a stale saved offset", () => {
  const mem = createScrollMemory("NVDA")
  rememberScroll(mem, 980)
  assert.equal(transitionScroll(mem, false, true), 0)
  syncResetKey(mem, "AAPL")
  assert.equal(transitionScroll(mem, true, false), null)
})

test("negative scroll offsets (iOS rubber-band) clamp to 0", () => {
  const mem = createScrollMemory("all")
  rememberScroll(mem, -32)
  assert.equal(transitionScroll(mem, false, true), 0)
  assert.equal(transitionScroll(mem, true, false), 0)
})
