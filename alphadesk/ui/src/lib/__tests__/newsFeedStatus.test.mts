/** What an empty news window says about its sources (lib/newsFeedStatus.ts).
 *
 *     pnpm test
 */
import { test } from "node:test"
import assert from "node:assert/strict"
import { feedStates, headline } from "../newsFeedStatus.ts"

const key = (provider: string, extra: object = {}) =>
  ({ seam: "news", provider, key_hint: "····abcd", created_at: "2026-12-01T00:00:00Z", last_used_at: null, ...extra }) as never
const source = (provider: string, label: string, extra: object = {}) =>
  ({ provider, label, note: "", on: false, feed: true, ...extra }) as never

test("a refused key and three switched-off sources read as nothing arriving, the broken one first", () => {
  const s = feedStates(
    [key("alpaca", { problem: "key refused (401)", stories_24h: 0 })],
    [source("tradingview", "TradingView"), source("finviz", "Finviz"), source("websearch", "Web search"),
     source("pagereader", "Linked page", { feed: false })])
  assert.deepEqual(s.map(x => [x.label, x.kind]), [["Alpaca", "problem"], ["Finviz", "off"], ["TradingView", "off"], ["Web search", "off"]])
  assert.equal(s[0].line, "key refused (401)")
  assert.equal(headline(s), "Nothing is reaching this window.")
})

test("the linked-page reader is not listed: it is not a feed", () => {
  assert.equal(feedStates([], [source("pagereader", "Linked page", { feed: false, on: true })]).length, 0)
})

test("a switch that is on and has delivered says how many, and a connected feed with none says so", () => {
  const s = feedStates(
    [key("finnhub", { stories_24h: 0 }), key("fmp", { stories_24h: 1 })],
    [source("tradingview", "TradingView", { on: true, stories_24h: 120 })])
  assert.deepEqual(s.map(x => [x.label, x.kind, x.line]), [
    ["Finnhub", "quiet", "connected, nothing arrived in the last 24 hours"],
    ["Financial Modeling Prep", "working", "1 story in the last 24 hours"],
    ["TradingView", "working", "120 stories in the last 24 hours"],
  ])
  assert.equal(headline(s), "Some sources are delivering; nothing is in this window yet.")
})

test("every source healthy and silent is a quiet window, not a fault", () => {
  const s = feedStates([key("alpaca", { stories_24h: 0 })], [source("tradingview", "TradingView", { on: true, stories_24h: 0 })])
  assert.equal(headline(s), "Your sources are connected and have delivered nothing in the last 24 hours.")
})

test("with no source at all it says so", () => {
  assert.equal(headline(feedStates([], [])), "No news source is connected.")
})

test("a switched-on source that is failing is a problem, not a quiet one", () => {
  const s = feedStates([], [source("finviz", "Finviz", { on: true, problem: "the site refused this server" })])
  assert.deepEqual(s.map(x => [x.kind, x.line]), [["problem", "the site refused this server"]])
})

test("other seams' keys are not news feeds", () => {
  assert.equal(feedStates([{ ...key("polygon"), seam: "prices" } as never], []).length, 0)
})
