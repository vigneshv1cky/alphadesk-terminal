import * as React from "react"
import { cn } from "@/lib/utils"
import { useBoardLocked } from "@/lib/boardLock"
import type { LayoutApi, PanelDef } from "@/lib/boardLayout"
import { BoardLocksContext, DraftBoxesContext, FreeCanvasContext, LiveRectContext } from "@/components/terminal"
import { TILE_PX, bandFor } from "@/lib/tileHeight"
import {
  GUTTER, MIN_H, ROW, bottom, hitsFixed, materialize, moveBox, moveRect, resizeBox, resizeRect, rowsFor, settle, toRect, unitW,
  type Box, type Canvas, type Rect,
} from "@/lib/boardFree"

/** THE BOARD, ARRANGED BY HAND (2026-12-12, the owner, after showing a screen
 * recording of Yahoo's AlphaSpace: "we should be able to what I did here to
 * customize").
 *
 *   * MOVE a tile to any place: drag its header. It goes where the hand puts
 *     it, a tile in its way is pushed down, and empty space stays empty.
 *   * RESIZE from any edge or corner: pull it. Width and height are free (to
 *     the board's 48ths and 10px rows, lib/boardFree), and the edge opposite
 *     the one you hold stays where it is.
 *
 * Others shuffle LIVE while the hand moves, and the result is stored when it
 * lets go (Escape cancels). A board that has only ever been laid out by the
 * grid is converted on the first gesture from where its tiles ARE, rounded to
 * the fine grid, so picking one up moves nothing. Reset in the Customize panel
 * hands it back to the grid.
 *
 * THE HANDLES LIVE IN THE GUTTER, outside the tile, drawn for the tile under
 * the pointer only: a tile clips its own edges and its body scrolls, so a
 * handle inside would sit on the scrollbar, and a board at rest shows none.
 *
 * Desktop and mouse only for the gestures (over 900px, fine pointer). A board
 * arranged by hand is DRAWN wherever the screen is wide enough for twelve
 * columns; below that it is one column, in the order a reader's eye takes
 * them: top to bottom, then left to right.
 */
type Layout = Pick<LayoutApi<PanelDef>, "items" | "free" | "setBoxes" | "setLocked">

const DRAG_FROM = 5
const EDGE = 64

function useMedia(query: string): boolean {
  const [on, setOn] = React.useState(() => typeof window !== "undefined" && window.matchMedia(query).matches)
  React.useEffect(() => {
    const m = window.matchMedia(query)
    const f = () => setOn(m.matches)
    f()
    m.addEventListener("change", f)
    return () => m.removeEventListener("change", f)
  }, [query])
  return on
}

function scrollParent(el: HTMLElement | null): HTMLElement | null {
  for (let p = el?.parentElement ?? null; p; p = p.parentElement) {
    const o = getComputedStyle(p).overflowY
    if ((o === "auto" || o === "scroll") && p.scrollHeight > p.clientHeight) return p
  }
  return null
}

const CURSOR: Record<string, string> = { n: "ns-resize", s: "ns-resize", e: "ew-resize", w: "ew-resize", ne: "nesw-resize", sw: "nesw-resize", nw: "nwse-resize", se: "nwse-resize" }

/** Whether this screen can arrange a board by hand: wide enough for the
 * twelve columns and a mouse in the hand. */
export function useCanArrange(): boolean {
  return useMedia("(min-width: 901px) and (pointer: fine)")
}

export function Collage({ layout, className, children }: {
  layout: Layout
  className?: string
  children: React.ReactNode
}) {
  const wide = useMedia("(min-width: 901px)")
  // LOCKED, A TILE STAYS WHERE IT IS (lib/boardLock): no grips, no handles, no
  // gesture. The board is still DRAWN as arranged: `shown` below reads `wide`.
  const [locked] = useBoardLocked()
  const canDrag = useCanArrange() && !locked
  const ref = React.useRef<HTMLDivElement>(null)
  const busy = React.useRef(false)
  const layoutRef = React.useRef(layout)
  layoutRef.current = layout
  const [canvas, setCanvas] = React.useState<Canvas | null>(null)
  const [hot, setHot] = React.useState<{ id: string; box: Rect } | null>(null)
  const [draft, setDraft] = React.useState<Record<string, Box> | null>(null)
  const [active, setActive] = React.useState<{ id: string; resizing: boolean } | null>(null)
  const [settling, setSettling] = React.useState(false)
  // The tile in the hand, drawn where the pointer has it rather than where it
  // will land (see moveRect in lib/boardFree).
  const [live, setLive] = React.useState<{ id: string; rect: Rect } | null>(null)

  const read = (): Canvas | null => {
    const el = ref.current
    if (!el) return null
    const cs = getComputedStyle(el)
    return {
      width: el.clientWidth,
      pad: parseFloat(cs.paddingLeft) || GUTTER,
      padRight: parseFloat(cs.paddingRight) || GUTTER,
      gap: parseFloat(cs.columnGap) || GUTTER,
      padTop: parseFloat(cs.paddingTop) || 0,
    }
  }
  React.useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const measure = () => {
      const next = read()
      if (!next) return
      setCanvas(c => (c && c.width === next.width && c.pad === next.pad && c.padRight === next.padRight && c.gap === next.gap && c.padTop === next.padTop ? c : next))
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const board = () => ref.current!.getBoundingClientRect()
  const tileEl = (id: string) =>
    ref.current?.querySelector<HTMLElement>(`[data-slot="widget"][data-tile-id="${CSS.escape(id)}"]`) ?? null
  const rectOf = (el: Element): Rect => {
    const r = el.getBoundingClientRect(), b = board()
    return { left: r.left - b.left, top: r.top - b.top, width: r.width, height: r.height }
  }

  // THE BOARD AS IT WILL BE DRAWN. A tile placed by hand is drawn by its box
  // on any screen wide enough for the grid's twelve columns; a gesture draws
  // the whole board by box from its first move, even one the grid laid out.
  const shown = wide && canvas && (layout.free || draft) ? canvas : null
  const boxes: Record<string, Box> = React.useMemo(() => {
    if (draft) return draft
    const b: Record<string, Box> = {}
    for (const i of layout.items) if (i.box) b[i.def.id] = i.box
    return b
  }, [draft, layout.items])

  // A committed drag is held on screen until the layout has caught up with it,
  // so the tiles do not flash back to where they were for a frame.
  React.useEffect(() => {
    if (!settling || !draft) return
    const same = layout.items.length > 0 && layout.items.every(i => {
      const d = draft[i.def.id]
      return !d || (i.box && i.box.x === d.x && i.box.y === d.y && i.box.w === d.w && i.box.h === d.h)
    })
    if (same) { setSettling(false); setDraft(null) }
  }, [settling, draft, layout.items])
  React.useEffect(() => {
    if (!settling) return
    const t = setTimeout(() => { setSettling(false); setDraft(null) }, 1200)
    return () => clearTimeout(t)
  }, [settling])

  /** Follow the pointer until it is released, cancelled or Escape is pressed;
   * scroll the page while it is near the top or bottom edge, so a tile can be
   * carried down a long board. `step` gets the pointer and how far the page
   * has scrolled since the gesture began. */
  const track = (cursor: string, step: (p: { clientX: number; clientY: number }, scrolled: number) => void,
                 up: () => void, cancel: () => void, from: { x: number; y: number }) => {
    busy.current = true
    document.body.classList.add("board-gesture")
    document.body.style.cursor = cursor
    // THE POINTER IS WHERE IT WAS PRESSED until it moves (2026-12-12, the owner:
    // "just clicking the resize options shrinks the panel"). It started at
    // (0, 0), the top-left corner of the window, so a press held for a single
    // frame read as a pointer parked at the top edge: the page scrolled up and
    // the first step ran from there, taking a tile to the top-left or a pulled
    // edge to its minimum. Nothing here acts until the pointer has really moved.
    const last = { clientX: from.x, clientY: from.y }
    let moved = false
    const sp = scrollParent(ref.current)
    const at = () => (sp ? sp.scrollTop : window.scrollY)
    const at0 = at()
    let raf = 0
    const loop = () => {
      const r = sp ? sp.getBoundingClientRect() : { top: 0, bottom: window.innerHeight }
      let dy = 0
      if (!moved) { /* a press that has not moved scrolls nothing */ }
      else if (last.clientY < r.top + EDGE) dy = -Math.ceil((r.top + EDGE - last.clientY) / 4)
      else if (last.clientY > r.bottom - EDGE) dy = Math.ceil((last.clientY - (r.bottom - EDGE)) / 4)
      dy = Math.max(-28, Math.min(28, dy))
      if (dy) {
        if (sp) sp.scrollTop += dy
        else window.scrollBy(0, dy)
        step(last, at() - at0)
      }
      raf = requestAnimationFrame(loop)
    }
    const onMove = (e: PointerEvent) => { moved = true; last.clientX = e.clientX; last.clientY = e.clientY; step(e, at() - at0) }
    const done = () => {
      cancelAnimationFrame(raf)
      window.removeEventListener("pointermove", onMove)
      window.removeEventListener("pointerup", onUp)
      window.removeEventListener("pointercancel", onAbort)
      window.removeEventListener("keydown", onKey)
      document.body.classList.remove("board-gesture")
      document.body.style.cursor = ""
      busy.current = false
    }
    const onUp = () => { done(); up() }
    const onAbort = () => { done(); cancel() }
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onAbort() }
    window.addEventListener("pointermove", onMove)
    window.addEventListener("pointerup", onUp)
    window.addEventListener("pointercancel", onAbort)
    window.addEventListener("keydown", onKey)
    raf = requestAnimationFrame(loop)
  }

  /** The board's boxes as a gesture starts: the stored ones, or — for a board
   * the grid laid out — where each tile is now, converted. */
  const begin = () => {
    const c = read()
    if (!c) return null
    const items = layoutRef.current.items
    const order = items.map(i => i.def.id)
    const band = bandFor(window.innerWidth, window.innerHeight)
    const minH: Record<string, number> = {}
    for (const i of items) minH[i.def.id] = i.def.minStep != null ? rowsFor(TILE_PX[band][i.def.minStep], c.gap) : MIN_H
    let base: Record<string, Box>
    if (layoutRef.current.free) {
      base = {}
      for (const i of items) if (i.box) base[i.def.id] = i.box
    } else {
      base = materialize(items.map(i => {
        const el = tileEl(i.def.id)
        return { id: i.def.id, rect: el ? rectOf(el) : null }
      }), c, minH)
    }
    return { c, order, minH, base }
  }

  /** One gesture, either kind: `shape` turns the hand's distance, in board
   * units, into the tile's new box. */
  const gesture = (id: string, cursor: string, resizing: boolean, start: { x: number; y: number }, threshold: number,
                   shape: (b: Box, dx: number, dy: number, minH: number) => Box,
                   follow: (r: Rect, dx: number, dy: number, c: Canvas, minHeight: number) => Rect) => {
    // LOCKED TILES (2026-12-12, "individual locks"): a locked tile starts no
    // gesture, and is an obstacle to the tile in the hand, which stops at its
    // edge rather than pushing it.
    const fixed = layoutRef.current.items.filter(i => i.locked).map(i => i.def.id)
    if (fixed.includes(id)) return
    let g: ReturnType<typeof begin> = null
    let latest: Record<string, Box> | null = null
    let from: Rect | null = null, held: Rect | null = null
    const end = () => {
      tileEl(id)?.removeAttribute("data-dragging")
      setActive(null)
      setDraft(null)
      setLive(null)
      setSettling(false)
    }
    track(cursor, ({ clientX, clientY }, scrolled) => {
      if (!g) {
        if (Math.hypot(clientX - start.x, clientY - start.y) < threshold) return
        g = begin()
        if (!g) return
        const el = tileEl(id)
        from = el ? rectOf(el) : null
        setHot(null)
        setActive({ id, resizing })
        tileEl(id)?.setAttribute("data-dragging", "")
      }
      const u = unitW(g.c)
      const dx = Math.round((clientX - start.x) / u)
      const dy = Math.round((clientY - start.y + scrolled) / ROW)
      const wanted = shape(g.base[id], dx, dy, g.minH[id])
      // A LOCKED TILE IS A WALL, NOT A TRAP: a hand that runs into one slides
      // along it. If the wanted place sits on a locked tile, the half of the
      // move that is still clear is kept — the horizontal and the vertical in
      // turn, from the last place that was — and if neither is, the tile stays
      // where it was.
      const prev = latest?.[id] ?? g.base[id]
      const slide = [wanted, { ...wanted, y: prev.y, h: prev.h }, { ...wanted, x: prev.x, w: prev.w }]
      const at = slide.findIndex(b => !hitsFixed(b, id, g!.base, fixed))
      if (at < 0) return
      const next = slide[at]
      latest = settle({ ...g.base, [id]: next }, g.order, id, fixed)
      // The tile is DRAWN where the pointer has it, to the pixel; the box
      // above is only where it will land, and what the others make way for.
      if (from) {
        let r = follow(from, clientX - start.x, clientY - start.y + scrolled, g.c, g.minH[id] * ROW - g.c.gap)
        if (held && at === 1) r = { ...r, top: held.top, height: held.height }
        if (held && at === 2) r = { ...r, left: held.left, width: held.width }
        held = r
        setLive({ id, rect: r })
      }
      setDraft(latest)
    }, () => {
      if (g && latest) {
        tileEl(id)?.removeAttribute("data-dragging")
        setActive(null)
        setLive(null)
        setSettling(true)
        layoutRef.current.setBoxes(latest)
      } else end()
    }, end, start)
  }

  /** MOVE: a press on a tile's GRIP, the button at the left of its header
   * (2026-12-12, the owner: "we should be able to drag, only we use at the
   * button on the left side"). Not the header: a press there selects a title,
   * opens a list or starts a scroll, and none of that should carry a tile off. */
  const onPointerDown = (e: React.PointerEvent) => {
    if (!canDrag || busy.current || e.button !== 0 || e.ctrlKey || e.pointerType === "touch") return
    const t = e.target as Element
    const grip = t.closest('[data-slot="tile-grip"]')
    const tile = grip?.closest<HTMLElement>("[data-tile-id]")
    if (!grip || !tile) return
    e.preventDefault()
    gesture(tile.dataset.tileId!, "grabbing", false, { x: e.clientX, y: e.clientY }, DRAG_FROM,
      (b, dx, dy, minH) => moveBox(b, dx, dy, minH),
      (r, dx, dy, c) => moveRect(r, dx, dy, c))
  }

  /** RESIZE: a press on one of the handles. */
  const startResize = (e: React.PointerEvent, edge: string) => {
    if (!hot || busy.current || e.button !== 0) return
    e.preventDefault()
    // A pull begins after 3px, like a move after 5: a click on a handle is a click.
    gesture(hot.id, CURSOR[edge], true, { x: e.clientX, y: e.clientY }, 3,
      (b, dx, dy, minH) => resizeBox(b, edge, dx, dy, minH),
      (r, dx, dy, c, minHeight) => resizeRect(r, edge, dx, dy, c, minHeight))
  }

  /** WHICH TILE THE HANDLES BELONG TO: the one under the pointer. The
   * handles carry the tile's id too, so moving onto one keeps it. */
  const onPointerMove = (e: React.PointerEvent) => {
    if (!canDrag || busy.current) return
    const id = (e.target as Element).closest<HTMLElement>("[data-tile-id]")?.dataset.tileId ?? null
    if (!id) { if (hot) setHot(null); return }
    if (hot?.id === id) return
    const el = tileEl(id)
    if (el) setHot({ id, box: rectOf(el) })
  }

  // A tile that changes size while its handles are showing (rows landing in a
  // movers table, or a neighbour's drag) takes them with it.
  const hotId = hot?.id
  React.useEffect(() => {
    if (!hotId || !ref.current) return
    const el = tileEl(hotId)
    if (!el) return
    const follow = () => setHot(h => (h && h.id === hotId ? { id: hotId, box: rectOf(el) } : h))
    const ro = new ResizeObserver(follow)
    ro.observe(el)
    ro.observe(ref.current)
    return () => ro.disconnect()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hotId])

  const lockedIds = React.useMemo(() => new Set(layout.items.filter(i => i.locked).map(i => i.def.id)), [layout.items])
  const locks = React.useMemo(() => ({
    ids: lockedIds,
    toggle: (id: string) => layoutRef.current.setLocked(id, !layoutRef.current.items.find(i => i.def.id === id)?.locked),
  }), [lockedIds])

  // The canvas is as tall as its lowest tile plus room to pull one lower.
  const rows = bottom(boxes)
  const style = shown ? { height: (shown.padTop ?? 0) + rows * ROW + 40 } : undefined
  const tip = active?.resizing && shown && draft?.[active.id] ? (live?.id === active.id ? live.rect : toRect(draft[active.id], shown)) : null
  // Where the tile in the hand will land if it is let go now.
  const landing = active && shown && draft?.[active.id] ? toRect(draft[active.id], shown) : null

  return (
    <FreeCanvasContext.Provider value={shown}>
      <DraftBoxesContext.Provider value={draft}>
       <BoardLocksContext.Provider value={locks}>
        <LiveRectContext.Provider value={live}>
        <div
          ref={ref}
          data-drag={canDrag ? "" : undefined}
          data-free={shown ? "" : undefined}
          data-gesture={active ? "" : undefined}
          data-settling={settling ? "" : undefined}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerLeave={() => { if (!busy.current) setHot(null) }}
          style={style}
          className={cn("collage relative", className)}
        >
          {landing && (
            <div aria-hidden="true" className="pointer-events-none absolute z-0 rounded-lg border border-dashed border-foreground/30 bg-foreground/[0.04]"
                 style={{ left: landing.left, top: landing.top, width: landing.width, height: landing.height }} />
          )}
          {children}
          {canDrag && hot && !active && !lockedIds.has(hot.id) && (
            <>
              {/* RESIZE: A PILL ON EACH EDGE, AND NO DOTS ON THE CORNERS
                  (2026-12-12, the owner: "dont like the 4 dots in 4 corners",
                  and of the chevron buttons tried next, "the ones u had
                  previously was good"). The corners still grab, with nothing
                  drawn: the cursor says what they do. Moving has its own
                  button, the grip in a tile's header. */}
              {(["e", "w"] as const).map(edge => (
                <Handle key={edge} id={hot.id} edge={edge} onDown={startResize} pill="h-11 w-1"
                        style={{ left: edge === "e" ? hot.box.left + hot.box.width : hot.box.left - 12, top: hot.box.top + 16, width: 12, height: Math.max(28, hot.box.height - 32) }} />
              ))}
              {(["n", "s"] as const).map(edge => (
                <Handle key={edge} id={hot.id} edge={edge} onDown={startResize} pill="h-1 w-11"
                        style={{ left: hot.box.left + 16, top: edge === "s" ? hot.box.top + hot.box.height : hot.box.top - 12, width: Math.max(28, hot.box.width - 32), height: 12 }} />
              ))}
              {(["ne", "nw", "se", "sw"] as const).map(edge => (
                <Handle key={edge} id={hot.id} edge={edge} onDown={startResize}
                        style={{
                          left: edge.includes("e") ? hot.box.left + hot.box.width : hot.box.left - 14,
                          top: edge.includes("s") ? hot.box.top + hot.box.height : hot.box.top - 14,
                          width: 14, height: 14,
                        }} />
              ))}
            </>
          )}
          {tip && (
            <span className="pointer-events-none absolute z-30 rounded-md bg-foreground px-2 py-1 text-label font-semibold tabular-nums text-background"
                  style={{ left: tip.left + tip.width - 8, top: tip.top + tip.height - 8, transform: "translate(-100%, -100%)" }}>
              {Math.round(tip.width)} × {Math.round(tip.height)}
            </span>
          )}
        </div>
        </LiveRectContext.Provider>
       </BoardLocksContext.Provider>
      </DraftBoxesContext.Provider>
    </FreeCanvasContext.Provider>
  )
}

function Handle({ id, edge, pill, style, onDown }: {
  id: string
  edge: string
  /** What is drawn at the middle of the edge; nothing for a corner. */
  pill?: string
  style: React.CSSProperties
  onDown: (e: React.PointerEvent, edge: string) => void
}) {
  return (
    <div data-tile-id={id} onPointerDown={e => onDown(e, edge)} style={{ ...style, cursor: CURSOR[edge] }}
         className="group absolute z-30 flex items-center justify-center">
      {pill && <span className={cn("block rounded-full bg-foreground/30 transition-colors group-hover:bg-foreground/70", pill)} />}
    </div>
  )
}
