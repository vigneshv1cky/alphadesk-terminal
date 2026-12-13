import assert from "node:assert/strict"
import test from "node:test"
import { groupSimilarStories, headlineTokens } from "../newsDedupe.ts"

const mk = (id: string, title: string, published_at: string) => ({ article_id: id, title, published_at })

test("wire prefixes and stopwords are stripped when tokenizing", () => {
  const t = headlineTokens("UPDATE 1-NVIDIA reports record Q3 data center revenue")
  assert.ok(t.has("nvidia") && t.has("record") && t.has("revenue"))
  assert.ok(!t.has("update") && !t.has("reports"))
})

test("near-duplicate headlines within 12 hours collapse under the newest story", () => {
  const stories = [
    mk("1", "UPDATE 1-Micron could bump Nvidia as the S&P 500 top profit grower this year", "2026-12-13T15:00:00Z"),
    mk("2", "Micron could bump Nvidia as the S&P 500's top profit grower this year", "2026-12-13T14:55:00Z"),
    mk("3", "Apple announces new Mac desktop lineup for developers", "2026-12-13T14:50:00Z"),
  ]
  const grouped = groupSimilarStories(stories)
  assert.equal(grouped.length, 2)
  assert.equal(grouped[0].lead.article_id, "1")
  assert.deepEqual(grouped[0].similar.map(s => s.article_id), ["2"])
  assert.equal(grouped[1].lead.article_id, "3")
  assert.equal(grouped[1].similar.length, 0)
})

test("identical headlines more than 12 hours apart stay separate", () => {
  const stories = [
    mk("1", "Federal Reserve holds interest rates steady at meeting", "2026-12-13T18:00:00Z"),
    mk("2", "Federal Reserve holds interest rates steady at meeting", "2026-12-12T10:00:00Z"),
  ]
  const grouped = groupSimilarStories(stories)
  assert.equal(grouped.length, 2)
})
