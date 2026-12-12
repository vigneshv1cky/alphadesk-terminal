/** Board layout strings: hidden panels recorded, new panels shown
 * (lib/layoutEntries.ts).
 *
 *     pnpm test
 */
import { test } from "node:test"
import assert from "node:assert/strict"
import { parseLayout, resolveLayout, serializeLayout, withdrawDefaults } from "../layoutEntries.ts"

const analysis = [
  { id: "chart" }, { id: "filings" }, { id: "performance" }, { id: "stats" }, { id: "history" }, { id: "news" },
]
const ids = (entries: { id: string }[]) => entries.map(e => e.id)

test("a layout saved before panels were added shows them next to the panel they follow", () => {
  const got = resolveLayout("chart,filings,news", analysis, true)
  assert.deepEqual(ids(got), ["chart", "filings", "performance", "stats", "history", "news"])
})

test("a reordered layout keeps its order and seats a new panel after its page predecessor", () => {
  const got = resolveLayout("news,chart:8,filings", analysis, true)
  assert.deepEqual(ids(got), ["news", "chart", "filings", "performance", "stats", "history"])
  assert.equal(got[1].span, 8)
})

test("a panel the reader hid stays hidden", () => {
  const got = resolveLayout("chart,filings,news,-stats,-history", analysis, true)
  assert.deepEqual(ids(got), ["chart", "filings", "performance", "news"])
})

test("a view does not gain new tiles, and opt-in tiles never join on their own", () => {
  assert.deepEqual(ids(resolveLayout("chart,news", analysis, false)), ["chart", "news"])
  const withOptIn = [...analysis, { id: "heatmap", optIn: true }]
  assert.ok(!ids(resolveLayout("chart", withOptIn, true)).includes("heatmap"))
})

test("no layout, or none of its panels here, is the default board", () => {
  assert.deepEqual(resolveLayout("", analysis, true), [])
  assert.deepEqual(resolveLayout("gone,-stats", analysis, true), [])
})

test("saving records every default panel not shown, and keeps hides for panels this page lacks", () => {
  const s = serializeLayout([{ id: "chart", span: 8 }, { id: "news", span: null }], analysis, true, new Set(["elsewhere", "stats"]))
  assert.equal(s, "chart:8,news,-filings,-performance,-stats,-history,-elsewhere")
  const back = parseLayout(s, analysis)
  assert.deepEqual(ids(back.visible), ["chart", "news"])
  assert.ok(back.hidden.has("elsewhere"))
  assert.equal(serializeLayout([{ id: "chart", span: null }], analysis, false), "chart")
})

test("a tile's place in its row round-trips, and left is not written", () => {
  const all = [{ id: "news" }, { id: "chart" }, { id: "tape" }]
  const raw = "news:6@c,chart:4@r,tape:8"
  const { visible } = parseLayout(raw, all)
  assert.deepEqual(visible, [
    { id: "news", span: 6, align: "center" },
    { id: "chart", span: 4, align: "right" },
    { id: "tape", span: 8 },
  ])
  assert.equal(serializeLayout(visible, all, false), raw)
  // A place on an auto-width tile is kept too; an unknown place is dropped.
  assert.deepEqual(parseLayout("news@c,chart@x", all).visible, [{ id: "news", span: null, align: "center" }, { id: "chart", span: null }])
})

test("a tile's height rides beside its span and place", () => {
  const all = [{ id: "chart" }, { id: "news" }]
  // Every form parses: bare, with a span, and with a span and a place.
  assert.deepEqual(parseLayout("chart~3", all).visible, [{ id: "chart", span: null, height: 3 }])
  assert.deepEqual(parseLayout("chart:6~1", all).visible, [{ id: "chart", span: 6, height: 1 }])
  assert.deepEqual(parseLayout("chart:6@c~2", all).visible,
                   [{ id: "chart", span: 6, align: "center", height: 2 }])
  // NO HEIGHT IS NOT HEIGHT ZERO: a tile without a step keeps its own
  // default, which is what every board saved before this feature holds.
  assert.deepEqual(parseLayout("chart:6@c", all).visible,
                   [{ id: "chart", span: 6, align: "center" }])
})

test("a step this build does not know is dropped, not clamped", () => {
  // A link from a deployment with more steps than this one. The tile's own
  // default is a better answer than the nearest step we happen to have —
  // clamping would silently render a height the writer never chose.
  const all = [{ id: "chart" }]
  assert.deepEqual(parseLayout("chart~9", all).visible, [{ id: "chart", span: null }])
  assert.deepEqual(parseLayout("chart~x", all).visible, [{ id: "chart", span: null }])
  assert.deepEqual(parseLayout("chart~-1", all).visible, [{ id: "chart", span: null }])
})

test("the whole ladder survives a round trip, extra small included", () => {
  // Step 0 is Extra small and a real choice, so it must SURVIVE being written
  // down. Truthiness dropped it in two places when it was added — the layout
  // string simply lost the size and the tile came back at the default.
  const all = [{ id: "chart" }]
  for (const h of [0, 1, 2, 3, 4]) {
    const raw = `chart~${h}`
    const parsed = parseLayout(raw, all).visible
    assert.deepEqual(parsed, [{ id: "chart", span: null, height: h }], `step ${h} did not parse`)
    assert.equal(serializeLayout(parsed, all, false), raw, `step ${h} did not serialize`)
  }
})

test("a board saved with the retired Fill step reads as Extra large", () => {
  // Fill was step 4 before it was removed, and 4 is now Extra large. That is
  // the closest thing left to what Fill meant — the largest size the screen
  // offers — so such a board lands somewhere sensible rather than nowhere.
  // Stated because it is a coincidence of numbering, not a design: if the
  // ladder is ever extended again, check what an old step now collides with.
  const all = [{ id: "chart" }]
  assert.deepEqual(parseLayout("chart~4", all).visible,
                   [{ id: "chart", span: null, height: 4 }])
})

test("a height survives a round trip and is omitted when unset", () => {
  const all = [{ id: "chart" }, { id: "news" }]
  const raw = "chart:6@c~3,news:6"
  const back = serializeLayout(parseLayout(raw, all).visible, all, false)
  assert.equal(back, raw)
  assert.equal(serializeLayout([{ id: "chart", span: 6, height: null }], all, false), "chart:6")
})

test("a Markets board arranged while Session high was a default loses it", () => {
  const raw = "news-tape:6,market-chart:6,session-high,equity-overview~3"
  assert.equal(withdrawDefaults("markets", raw, "2026-10-27T18:55:00Z"), "news-tape:6,market-chart:6,equity-overview~3")
  // A board with no arrangement time predates everything.
  assert.equal(withdrawDefaults("markets", "session-high:6@c~2,market-chart", ""), "market-chart")
})

test("a reader who adds Session high back after the change keeps it", () => {
  const raw = "market-chart,session-high:12~1"
  assert.equal(withdrawDefaults("markets", raw, "2026-10-28T09:00:00Z"), raw)
})

test("withdrawing a Markets default touches no other page", () => {
  const raw = "chart,stats,session-high"
  assert.equal(withdrawDefaults("analysis", raw, ""), raw)
  assert.equal(withdrawDefaults("view:abc", raw, ""), raw)
})

test("a freely placed tile is written as its box and read back as the same", () => {
  const all = analysis
  const raw = "chart=0.0.24.41,news=24.0.24.58,filings:6~3"
  const { visible } = parseLayout(raw, all)
  assert.deepEqual(visible.map(e => [e.id, e.box ?? null, e.span]), [
    ["chart", { x: 0, y: 0, w: 24, h: 41 }, null],
    ["news", { x: 24, y: 0, w: 24, h: 58 }, null],
    ["filings", null, 6],
  ])
  assert.equal(serializeLayout(visible, all, false), raw)
})

test("a box that does not fit the board is dropped and the tile falls back to the flow", () => {
  const { visible } = parseLayout("chart=40.0.24.41,news=0.0.5.41,filings=0.0.24.3,stats=a.b.c.d,history=1.2.3", analysis)
  assert.deepEqual(visible.map(e => [e.id, e.box ?? null]), [
    ["chart", null], ["news", null], ["filings", null], ["stats", null], ["history", null],
  ])
})

test("a withdrawn default is found through a box too", () => {
  assert.equal(withdrawDefaults("markets", "chart=0.0.24.41,session-high=0.41.24.30,news", "2026-10-01T00:00:00Z"), "chart=0.0.24.41,news")
})

test("a tile locked in place is written with a trailing mark, whatever else it carries", () => {
  const raw = "chart=0.0.24.41!,news=24.0.24.58,filings:6@c~3!,stats:4!,history"
  const { visible } = parseLayout(raw, analysis)
  assert.deepEqual(visible.map(e => [e.id, !!e.locked]), [
    ["chart", true], ["news", false], ["filings", true], ["stats", true], ["history", false],
  ])
  assert.deepEqual(visible[0].box, { x: 0, y: 0, w: 24, h: 41 })
  assert.equal(visible[2].span, 6)
  assert.equal(visible[2].height, 3)
  assert.equal(serializeLayout(visible, analysis, false), raw)
})

test("a board nobody locked reads and writes as it always did", () => {
  const raw = "chart:8~2,filings@c,news"
  const { visible } = parseLayout(raw, analysis)
  assert.ok(visible.every(e => !e.locked))
  assert.equal(serializeLayout(visible, analysis, false), raw)
})

test("a withdrawn default is found through a lock mark too", () => {
  assert.equal(withdrawDefaults("markets", "chart!,session-high!,news", "2026-10-01T00:00:00Z"), "chart!,news")
})
