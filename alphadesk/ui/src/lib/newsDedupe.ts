/** GROUP NEAR-DUPLICATE WIRE HEADLINES (2026-12-13): several news feeds often
 * publish the same breaking story under slightly different headlines and URLs.
 * Grouping keeps strict newest-first order and never drops any story: the
 * newest headline leads the row and the rest tuck behind a "+N similar" toggle.
 * Pure, zero external calls. */

const STOP = new Set([
  "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
  "in", "is", "it", "its", "of", "on", "or", "that", "the", "to", "was", "were",
  "will", "with", "after", "amid", "into", "over", "says", "said", "reports",
])

const WIRE_PREFIX = /^(?:(?:update|rpt|brief|correct|corrected|exclusive|breaking)\s*\d*\s*[-:–—]\s*)+/i

export function headlineTokens(title: string): Set<string> {
  const cleaned = (title || "").replace(WIRE_PREFIX, "").toLowerCase()
  const words = cleaned.match(/[a-z0-9]{2,}/g) ?? []
  const out = new Set<string>()
  for (const w of words) {
    if (!STOP.has(w)) out.add(w)
  }
  return out
}

export function jaccard(a: Set<string>, b: Set<string>): { score: number; shared: number } {
  if (!a.size || !b.size) return { score: 0, shared: 0 }
  let shared = 0
  const [small, big] = a.size <= b.size ? [a, b] : [b, a]
  for (const t of small) if (big.has(t)) shared++
  const union = a.size + b.size - shared
  return { score: union ? shared / union : 0, shared }
}

export type StoryLike = { article_id: string; title: string; published_at: string | null }
export type StoryGroup<T extends StoryLike> = { lead: T; similar: T[] }

const WINDOW_MS = 12 * 3600 * 1000
const MIN_SCORE = 0.62
const MIN_SHARED = 3

/** Group near-duplicate headlines published within 12 hours of each other.
 * Assumes `stories` is already sorted newest-first and preserves that exact
 * order for every group lead. Pure. */
export function groupSimilarStories<T extends StoryLike>(stories: readonly T[]): StoryGroup<T>[] {
  const groups: { lead: T; similar: T[]; tokens: Set<string>; at: number }[] = []
  for (const story of stories) {
    const tokens = headlineTokens(story.title)
    const at = story.published_at ? Date.parse(story.published_at) : NaN
    let matched = false
    if (tokens.size >= MIN_SHARED) {
      // Only compare against recent groups (newest-first, so break once > 12h old).
      for (let i = groups.length - 1; i >= 0; i--) {
        const g = groups[i]
        if (Number.isFinite(at) && Number.isFinite(g.at) && Math.abs(g.at - at) > WINDOW_MS) {
          if (g.at - at > WINDOW_MS) break
          continue
        }
        const { score, shared } = jaccard(tokens, g.tokens)
        if (shared >= MIN_SHARED && score >= MIN_SCORE) {
          g.similar.push(story)
          matched = true
          break
        }
      }
    }
    if (!matched) groups.push({ lead: story, similar: [], tokens, at })
  }
  return groups.map(({ lead, similar }) => ({ lead, similar }))
}
