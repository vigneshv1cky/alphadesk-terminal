import { useCallback, useLayoutEffect, useRef } from "react"

/** KEEP THE READER'S PLACE IN A NEWS LIST (2026-12-13, the owner: "in news,
 * when i go inside a news and come back, its goes to top of news, and i need
 * to scroll down and find it").
 *
 * Inline readers (the Market News tile, Symbol News, the Chart side panel,
 * and the single-column News page) swap the story list for `<NewsReader>`
 * inside the same scrolling box. Because the reader is shorter than the list,
 * the browser clamps `scrollTop` to 0 while the story is open, and pressing
 * Back leaves the reader stranded at the top of the list.
 *
 * This remembers the list's `scrollTop` right before a story opens, starts
 * the opened story at the top, and puts the list straight back where it was
 * on the frame the reader closes. Changing the list's scope or filter clears
 * the saved offset so a different list never jumps.
 */

export type ScrollMemory = {
  saved: number | null
  resetKey: unknown
}

export function createScrollMemory(resetKey?: unknown): ScrollMemory {
  return { saved: null, resetKey }
}

/** Save the current scroll position right before opening a story. */
export function rememberScroll(mem: ScrollMemory, top: number): void {
  mem.saved = Math.max(0, top)
}

/** Clear any saved offset when the list itself changes (symbol, filter, view). */
export function syncResetKey(mem: ScrollMemory, resetKey: unknown): void {
  if (Object.is(mem.resetKey, resetKey)) return
  mem.resetKey = resetKey
  mem.saved = null
}

/** What `scrollTop` should become on a `reading` transition, or null to leave it alone. */
export function transitionScroll(mem: ScrollMemory, wasReading: boolean, reading: boolean): number | null {
  if (!wasReading && reading) return 0
  if (wasReading && !reading && mem.saved !== null) {
    const y = mem.saved
    mem.saved = null
    return y
  }
  return null
}

/** Find the nearest ancestor (or self) that scrolls vertically. Used when a
 * news list renders unframed inside a parent scroller (the Chart side panel). */
export function findScrollParent(el: HTMLElement | null): HTMLElement | null {
  let cur = el
  while (cur) {
    const ov = getComputedStyle(cur).overflowY
    if (ov === "auto" || ov === "scroll") return cur
    cur = cur.parentElement
  }
  return null
}

/** Remember and restore a list's scroll offset across an inline reader. */
export function useReturnScroll({
  reading,
  resetKey,
  getTop,
  setTop,
}: {
  reading: boolean
  resetKey?: unknown
  getTop: () => number
  setTop: (y: number) => void
}) {
  const mem = useRef<ScrollMemory>(createScrollMemory(resetKey))
  const wasReading = useRef(reading)
  const io = useRef({ getTop, setTop })
  io.current = { getTop, setTop }

  syncResetKey(mem.current, resetKey)

  useLayoutEffect(() => {
    const target = transitionScroll(mem.current, wasReading.current, reading)
    wasReading.current = reading
    if (target !== null) io.current.setTop(target)
  }, [reading])

  return useCallback(() => {
    rememberScroll(mem.current, io.current.getTop())
  }, [])
}
