import * as React from "react"
import { cn } from "@/lib/utils"
import type { LayoutApi, PanelDef } from "@/lib/boardLayout"
import { STEP_NAME, TILE_PX, bandFor, type TileStep } from "@/lib/tileHeight"
import { columnWidth, dropAt, spanAt, spanOf, spanWidth, stepAt, type Box, type Drop, type Placed } from "@/lib/boardDrag"

/** THE BOARD, DRAGGABLE (2026-12-12, the owner: "in alphaspace from yahoo, we
 * can freely drag and manage the Ui, can we do that here too?").
 *
 * Three gestures, all ending in the calls the Customize panel already makes,
 * so what is stored (and shared, and synced to the account) does not change:
 *
 *   * MOVE — drag a tile by its header. A bar shows where it will land;
 *     releasing puts it there.
 *   * WIDTH — drag the handle on a tile's right edge. It snaps to a column.
 *   * HEIGHT — drag the handle on its bottom edge. It snaps to the nearest of
 *     the five named heights for this screen (the chart's own floor holds).
 *
 * The corner does both. While a resize is under way a dashed outline shows
 * the size it will have, and the tile itself changes on release: a tile that
 * re-laid itself on every pixel would re-flow its neighbours and, for the
 * chart, re-fit its canvas under the hand.
 *
 * THE HANDLES LIVE IN THE GUTTER, not on the tile. A tile clips its own
 * edges and its body scrolls, so a handle drawn inside it would sit on the
 * scrollbar. They are drawn for the tile under the pointer only, so a board
 * at rest carries none of them.
 *
 * Desktop only: a mouse and more than 900px, where the grid is twelve columns.
 * Below that the grid is one column and a width means nothing, and on touch a
 * drag is a scroll. Escape cancels a gesture.
 */
type Layout = Pick<LayoutApi<PanelDef>, "items" | "moveTo" | "setSpan" | "setHeight">

const INTERACTIVE = 'button, a, input, select, textarea, label, summary, [role="button"], [role="tab"], [role="menuitem"], [contenteditable="true"]'
const DRAG_FROM = 5
const EDGE = 64

function useCanArrange(): boolean {
  const query = "(min-width: 901px) and (pointer: fine)"
  const [on, setOn] = React.useState(() => typeof window !== "undefined" && window.matchMedia(query).matches)
  React.useEffect(() => {
    const m = window.matchMedia(query)
    const f = () => setOn(m.matches)
    f()
    m.addEventListener("change", f)
    return () => m.removeEventListener("change", f)
  }, [])
  return on
}

function scrollParent(el: HTMLElement | null): HTMLElement | null {
  for (let p = el?.parentElement ?? null; p; p = p.parentElement) {
    const o = getComputedStyle(p).overflowY
    if ((o === "auto" || o === "scroll") && p.scrollHeight > p.clientHeight) return p
  }
  return null
}

type Resizing = { left: number; top: number; width: number; height: number; span: number; step: number; axis: Axis }
type Axis = "w" | "h" | "wh"
type Moving = { x: number; y: number; label: string; drop: Drop; tiles: Placed[]; gap: number }

export function Collage({ layout, className, children }: {
  layout: Layout
  className?: string
  children: React.ReactNode
}) {
  const enabled = useCanArrange()
  const ref = React.useRef<HTMLDivElement>(null)
  const busy = React.useRef(false)
  const layoutRef = React.useRef(layout)
  layoutRef.current = layout
  const [hot, setHot] = React.useState<{ id: string; box: Box } | null>(null)
  const [resizing, setResizing] = React.useState<Resizing | null>(null)
  const [moving, setMoving] = React.useState<Moving | null>(null)

  const board = () => ref.current!.getBoundingClientRect()
  const tileEl = (id: string) =>
    ref.current?.querySelector<HTMLElement>(`[data-slot="widget"][data-tile-id="${CSS.escape(id)}"]`) ?? null
  const boxOf = (el: Element): Box => {
    const r = el.getBoundingClientRect(), b = board()
    return { left: r.left - b.left, top: r.top - b.top, width: r.width, height: r.height }
  }
  const grid = () => {
    const cs = getComputedStyle(ref.current!)
    const gap = parseFloat(cs.columnGap) || 20
    const pad = parseFloat(cs.paddingLeft) || 20
    return { gap, colW: columnWidth(board().width, pad, gap) }
  }

  /** Follow the pointer until it is released, cancelled or Escape is pressed;
   * scroll the page while it is near the top or bottom edge, so a tile can be
   * carried down a long board. */
  const track = (cursor: string, step: (p: { clientX: number; clientY: number }) => void,
                 up: () => void, cancel: () => void) => {
    busy.current = true
    document.body.classList.add("board-gesture")
    document.body.style.cursor = cursor
    const last = { clientX: 0, clientY: 0 }
    const sp = scrollParent(ref.current)
    let raf = 0
    const loop = () => {
      const r = sp ? sp.getBoundingClientRect() : { top: 0, bottom: window.innerHeight }
      let dy = 0
      if (last.clientY < r.top + EDGE) dy = -Math.ceil((r.top + EDGE - last.clientY) / 4)
      else if (last.clientY > r.bottom - EDGE) dy = Math.ceil((last.clientY - (r.bottom - EDGE)) / 4)
      dy = Math.max(-28, Math.min(28, dy))
      if (dy) {
        if (sp) sp.scrollTop += dy
        else window.scrollBy(0, dy)
        step(last)
      }
      raf = requestAnimationFrame(loop)
    }
    const onMove = (e: PointerEvent) => { last.clientX = e.clientX; last.clientY = e.clientY; step(e) }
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

  /** MOVE: a press on a tile's header, anywhere that is not a control. */
  const onPointerDown = (e: React.PointerEvent) => {
    if (!enabled || busy.current || e.button !== 0 || e.ctrlKey || e.pointerType === "touch") return
    const t = e.target as Element
    if (t.closest(INTERACTIVE)) return
    const header = t.closest('[data-slot="widget-header"]')
    const tile = header?.closest<HTMLElement>("[data-tile-id]")
    if (!header || !tile) return
    const id = tile.dataset.tileId!
    const label = header.querySelector("h2")?.textContent?.trim() || id
    const sx = e.clientX, sy = e.clientY
    let started = false
    let tiles: Placed[] = []
    let drop: Drop = { to: -1, at: null }
    let gap = 20
    const settle = () => {
      tileEl(id)?.removeAttribute("data-dragging")
      setMoving(null)
    }
    track("grabbing", ({ clientX, clientY }) => {
      if (!started) {
        if (Math.hypot(clientX - sx, clientY - sy) < DRAG_FROM) return
        started = true
        setHot(null)
        gap = grid().gap
        tiles = layoutRef.current.items.map(({ def }) => {
          const el = tileEl(def.id)
          return el ? { id: def.id, ...boxOf(el) } : { id: def.id, left: 0, top: 0, width: 0, height: 0 }
        })
        tileEl(id)?.setAttribute("data-dragging", "")
      }
      const b = board()
      drop = dropAt(tiles, id, clientX - b.left, clientY - b.top, b.width)
      setMoving({ x: clientX, y: clientY, label, drop, tiles, gap })
    }, () => {
      const moved = started && drop.at !== null
      settle()
      if (moved) layoutRef.current.moveTo(id, drop.to)
    }, settle)
  }

  /** WIDTH, HEIGHT or both: a press on one of the handles. */
  const startResize = (e: React.PointerEvent, axis: Axis) => {
    if (!hot || busy.current || e.button !== 0) return
    e.preventDefault()
    const id = hot.id
    const el = tileEl(id)
    const item = layoutRef.current.items.find(i => i.def.id === id)
    if (!el || !item) return
    const box = boxOf(el)
    const { gap, colW } = grid()
    const px = TILE_PX[bandFor(window.innerWidth, window.innerHeight)]
    const floor = item.def.minStep ?? 0
    const nowSpan = spanOf(box.width, colW, gap)
    const nowStep = item.height
    let span = nowSpan, step: number = nowStep
    const show = () => setResizing({
      left: box.left, top: box.top, span, step, axis,
      width: axis === "h" ? box.width : spanWidth(span, colW, gap),
      height: axis === "w" ? box.height : px[step as TileStep],
    })
    setHot(null)
    show()
    track(axis === "w" ? "ew-resize" : axis === "h" ? "ns-resize" : "nwse-resize", ({ clientX, clientY }) => {
      const b = board()
      if (axis !== "h") span = spanAt(clientX - b.left, box.left, colW, gap)
      if (axis !== "w") step = stepAt(clientY - b.top, box.top, px, floor)
      show()
    }, () => {
      setResizing(null)
      if (span !== nowSpan) layoutRef.current.setSpan(id, span)
      if (step !== nowStep) layoutRef.current.setHeight(id, step as 0 | 1 | 2 | 3 | 4)
    }, () => setResizing(null))
  }

  /** WHICH TILE THE HANDLES BELONG TO: the one under the pointer. The
   * handles carry the tile's id too, so moving onto one keeps it. */
  const onPointerMove = (e: React.PointerEvent) => {
    if (!enabled || busy.current) return
    const id = (e.target as Element).closest<HTMLElement>("[data-tile-id]")?.dataset.tileId ?? null
    if (!id) { if (hot) setHot(null); return }
    if (hot?.id === id) return
    const el = tileEl(id)
    if (el) setHot({ id, box: boxOf(el) })
  }

  // A tile that changes size while its handles are showing (rows landing in a
  // movers table) takes them with it.
  const hotId = hot?.id
  React.useEffect(() => {
    if (!hotId || !ref.current) return
    const el = tileEl(hotId)
    if (!el) return
    const follow = () => setHot(h => (h && h.id === hotId ? { id: hotId, box: boxOf(el) } : h))
    const ro = new ResizeObserver(follow)
    ro.observe(el)
    ro.observe(ref.current)
    return () => ro.disconnect()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hotId])

  const item = hot ? layoutRef.current.items.find(i => i.def.id === hot.id) : null
  const aligned = !!item?.align
  const label = resizing
    ? [resizing.axis !== "h" ? `${resizing.span} of 12 columns` : "", resizing.axis !== "w" ? STEP_NAME[resizing.step as TileStep] : ""]
        .filter(Boolean).join(" · ")
    : ""
  const bar = (() => {
    if (!moving?.drop.at) return null
    const t = moving.tiles.find(x => x.id === moving.drop.at!.id)
    if (!t) return null
    const { side, axis } = moving.drop.at
    const off = moving.gap / 2 + 2
    return axis === "x"
      ? { left: side === "before" ? t.left - off : t.left + t.width + off - 4, top: t.top, width: 4, height: t.height }
      : { left: t.left, top: side === "before" ? t.top - off : t.top + t.height + off - 4, width: t.width, height: 4 }
  })()

  return (
    <div
      ref={ref}
      data-drag={enabled ? "" : undefined}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerLeave={() => { if (!busy.current) setHot(null) }}
      className={cn("collage relative", className)}
    >
      {children}
      {enabled && hot && !resizing && !moving && (
        <>
          {!aligned && (
            <Handle id={hot.id} cursor="cursor-ew-resize" onDown={e => startResize(e, "w")} pill="h-11 w-1"
                    style={{ left: hot.box.left + hot.box.width, top: hot.box.top + 16, width: 12, height: Math.max(28, hot.box.height - 32) }} />
          )}
          <Handle id={hot.id} cursor="cursor-ns-resize" onDown={e => startResize(e, "h")} pill="h-1 w-11"
                  style={{ left: hot.box.left + 16, top: hot.box.top + hot.box.height, width: Math.max(28, hot.box.width - 32), height: 12 }} />
          {!aligned && (
            <Handle id={hot.id} cursor="cursor-nwse-resize" onDown={e => startResize(e, "wh")} pill="size-2"
                    style={{ left: hot.box.left + hot.box.width, top: hot.box.top + hot.box.height, width: 14, height: 14 }} />
          )}
        </>
      )}
      {resizing && (
        <div className="pointer-events-none absolute z-30 rounded-lg border-2 border-dashed border-foreground/50 bg-foreground/5"
             style={{ left: resizing.left, top: resizing.top, width: resizing.width, height: resizing.height }}>
          <span className="absolute bottom-2 right-2 rounded-md bg-foreground px-2 py-1 text-label font-semibold text-background">{label}</span>
        </div>
      )}
      {bar && <div className="pointer-events-none absolute z-30 rounded-full bg-foreground/70" style={bar} />}
      {moving && (
        <div className="pointer-events-none fixed z-[60] rounded-md border border-card-border bg-card px-3 py-1.5 text-caption font-semibold text-foreground shadow-card"
             style={{ left: moving.x + 14, top: moving.y + 14 }}>
          {moving.label}
        </div>
      )}
    </div>
  )
}

function Handle({ id, cursor, pill, style, onDown }: {
  id: string
  cursor: string
  pill: string
  style: React.CSSProperties
  onDown: (e: React.PointerEvent) => void
}) {
  return (
    <div data-tile-id={id} onPointerDown={onDown} style={style}
         className={cn("group absolute z-30 flex items-center justify-center", cursor)}>
      <span className={cn("block rounded-full bg-foreground/30 transition-colors group-hover:bg-foreground/70", pill)} />
    </div>
  )
}
