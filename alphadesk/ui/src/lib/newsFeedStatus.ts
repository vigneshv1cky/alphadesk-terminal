import type { NewsSourceRow, UserKeyRow } from "./api.ts"
import { vendorLabel } from "./vendors.ts"

/** WHERE A READER'S NEWS SHOULD COME FROM, AND WHAT EACH SOURCE LAST DID
 * (2026-12-12, the owner, looking at a News tile that read "0 headlines" and
 * "no news in the window" on the live site: "I dont like situations like
 * this").
 *
 * An empty window used to say only that there was no news, which reads as
 * "nothing happened" when the truth was "nothing is arriving": a key the
 * vendor refused and three free sources never switched on. This turns the
 * two lists the Account page already has, the keyed feeds and the keyless
 * switches, into one line each, so the empty tile can say which is which.
 * Pure, so it is tested without a page. */

export type FeedState = {
  provider: string
  label: string
  /** problem: it failed or was refused; off: a switch not switched on;
   * quiet: connected and nothing arrived in 24 hours; working: stories arrived. */
  kind: "problem" | "off" | "quiet" | "working"
  line: string
}

const stories = (n: number) => `${n} ${n === 1 ? "story" : "stories"}`

export function feedStates(keys: UserKeyRow[], sources: NewsSourceRow[]): FeedState[] {
  const out: FeedState[] = []
  // The keyed feeds. A keyless source is listed once, below, from its switch.
  for (const k of keys) {
    if (k.seam !== "news" || k.scraped) continue
    const label = vendorLabel(k.provider) ?? k.provider
    if (k.problem) out.push({ provider: k.provider, label, kind: "problem", line: k.problem })
    else if ((k.stories_24h ?? 0) > 0) out.push({ provider: k.provider, label, kind: "working", line: `${stories(k.stories_24h!)} in the last 24 hours` })
    else out.push({ provider: k.provider, label, kind: "quiet", line: "connected, nothing arrived in the last 24 hours" })
  }
  // The keyless switches that are feeds (the linked-page reader is not one).
  for (const s of sources) {
    if (!s.feed) continue
    const label = s.label || vendorLabel(s.provider) || s.provider
    if (!s.on) out.push({ provider: s.provider, label, kind: "off", line: "switched off" })
    else if (s.problem) out.push({ provider: s.provider, label, kind: "problem", line: s.problem })
    else if ((s.stories_24h ?? 0) > 0) out.push({ provider: s.provider, label, kind: "working", line: `${stories(s.stories_24h!)} in the last 24 hours` })
    else out.push({ provider: s.provider, label, kind: "quiet", line: "switched on, nothing arrived in the last 24 hours" })
  }
  const order = { problem: 0, off: 1, quiet: 2, working: 3 } as const
  return out.sort((a, b) => order[a.kind] - order[b.kind] || a.label.localeCompare(b.label))
}

/** The sentence over the list. An empty window with a source that is failing
 * or off is a fault to fix; with every source healthy it is a quiet window. */
export function headline(states: FeedState[]): string {
  if (!states.length) return "No news source is connected."
  if (states.some(s => s.kind === "working")) return "Some sources are delivering; nothing is in this window yet."
  if (states.some(s => s.kind === "problem" || s.kind === "off")) return "Nothing is reaching this window."
  return "Your sources are connected and have delivered nothing in the last 24 hours."
}
