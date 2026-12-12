/** The layout lock's stored form (lib/boardLock.ts).
 *
 *     pnpm test
 */
import { test } from "node:test"
import assert from "node:assert/strict"
import { LOCK_KEY, parseLocked } from "../boardLock.ts"

test("only the stored one means locked", () => {
  assert.equal(parseLocked("1"), true)
})

test("nothing stored, or anything else, is unlocked: dragging is the default", () => {
  assert.equal(parseLocked(null), false)
  assert.equal(parseLocked(undefined), false)
  assert.equal(parseLocked(""), false)
  assert.equal(parseLocked("0"), false)
  assert.equal(parseLocked("true"), false)
})

test("the key is namespaced like the rest of the app's browser settings", () => {
  assert.match(LOCK_KEY, /^alphadesk\./)
})
