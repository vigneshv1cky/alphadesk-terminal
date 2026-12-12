/** The News page's board stories (2026-09-15).
 *
 * It once also told which of them were "new" since this browser last had the
 * page open, marked them on the page and counted them in the rail. All of
 * that went on 2026-12-12 at the owner's word ("remove this, we have filter
 * for that anyways"); what stays is which stories name a stock on the board,
 * for the accent bar and the On my board filter. `since` is kept so the
 * comparison is still pure and tested without a browser. */

export type Story = { article_id: string; published_at: string | null; tickers: string[] }

/** The stories naming any of `symbols`, and those of them published after
 * `since` (none are new before a first visit). */
export function boardStories(stories: Story[], symbols: string[], since: string | null): { onBoard: Set<string>; fresh: Set<string> } {
  const board = new Set(symbols.map(s => s.toUpperCase()))
  const onBoard = new Set<string>(), fresh = new Set<string>()
  const cut = since ? Date.parse(since) : NaN
  for (const s of stories) {
    if (!s.tickers.some(t => board.has(t.toUpperCase()))) continue
    onBoard.add(s.article_id)
    if (Number.isFinite(cut) && s.published_at && Date.parse(s.published_at) > cut) fresh.add(s.article_id)
  }
  return { onBoard, fresh }
}
