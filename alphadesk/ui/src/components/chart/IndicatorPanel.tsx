import { useLayoutEffect, useMemo, useRef, useState } from "react"
import { ChevronsDownUp, ChevronsUpDown, Eye, EyeOff, Settings2, X } from "lucide-react"
import { Btn, Dialog } from "@/components/terminal"
import { PALETTE } from "@/components/ChartDrawings"
import { AXIS_H } from "@/components/chart/ChartCanvas"
import { paneAxisLabel } from "@/components/chart/panes"
import { OVERLAY_WIDTH, indicatorDef, indicatorLabel, quantizeParam, type Indicator, type ParamDef } from "@/lib/indicators"
import { forgetIndicatorDefault, isIndicatorDefault, readIndicatorDefaults, saveIndicatorDefault } from "@/lib/indicatorDefaults"
import type { ChartEngine } from "@/lib/chartEngine"
import { cn } from "@/lib/utils"

/** ONE LEGEND FOR EVERYTHING ON THE CHART (2026-12-11, the owner: "can we
 * handle indicators a bit better? like how we show them, a bit more refined,
 * smarter").
 *
 * There were two, and neither was good. A line on the price had a row of
 * 11px text with three 14px buttons; a pane had its name and figures drawn
 * INTO the canvas as 10px text, with a gear and a cross that were text
 * glyphs in a 13px square. The figures in a pane carried no names, so MACD
 * read "-0.39 -15.10 -14.71" and the reader had to know the order.
 *
 * Every indicator is one chip now, the same on the price and in a pane: a
 * dot in its colour, its short name, its settings, then the figure at the
 * cursor (the newest bar when nothing is hovered) — each line of a
 * several-line reading under its own name. The controls are real buttons,
 * 20px, shown when the pointer or the keyboard is on the chip: hide (a line)
 * or fold (a pane), settings, remove. Double-clicking a chip does the first.
 *
 * WHAT IS SWITCHED ON AND NOT DRAWN IS LISTED TOO, greyed, with the reason:
 * an oscillator the feed cannot support, or one the range is too short for,
 * used to simply not appear.
 */

const ICON = "h-[12px] w-[12px]"
const ctl = "flex h-[20px] w-[20px] shrink-0 items-center justify-center rounded-sm text-muted-foreground hover:bg-foreground/10 hover:text-foreground"
function Chip({ color, name, params, dim, note, children, controls, label, onDoubleClick }: {
  color: string
  name: string
  params?: string
  /** Switched on, not showing: hidden by the reader, or not drawable. */
  dim?: boolean
  note?: string
  /** The figures. */
  children?: React.ReactNode
  controls: React.ReactNode
  label: string
  onDoubleClick?: () => void
}) {
  return (
    // Focusable, so the keyboard can bring the controls up as the pointer does.
    <div tabIndex={0} aria-label={label} onDoubleClick={onDoubleClick}
         className="group/chip relative flex h-[20px] min-w-0 items-center rounded-sm outline-none focus-visible:ring-1 focus-visible:ring-accent">
      <div className="flex h-[20px] min-w-0 items-center gap-1.5 rounded-sm bg-card/80 px-1.5 text-label leading-none backdrop-blur-[2px] group-hover/chip:bg-card">
        <span className={cn("h-[7px] w-[7px] shrink-0 rounded-full", dim && "opacity-40")} style={{ background: color }} />
        <span className={cn("shrink-0 font-semibold", dim ? "text-muted-foreground" : "text-foreground")}>{name}</span>
        {params && <span className="tnum shrink-0 text-muted-foreground">{params}</span>}
        {children}
        {note && <span className="truncate text-muted-foreground">{note}</span>}
      </div>
      {/* THE CONTROLS TAKE THEIR OWN ROOM (2026-12-12, the owner: "the popup
          that appears beside it falls on other indicator"). They used to float
          past the chip, over whatever stood to its right, which on a row of
          chips was the NEXT INDICATOR's legend (a 62px strip covering 1,200px
          of it, measured). They are part of the chip now: it widens by their
          width while it is pointed at and the chips after it make way. Flush
          against the chip, so there is no gap for the pointer to fall through
          on its way over. */}
      {/* Shown to the pointer, and to the KEYBOARD's focus only: a control
          that has just been pressed with the mouse keeps the focus, and with
          plain focus the strip stayed up after the pointer had gone. */}
      <div className="hidden pl-[3px] group-hover/chip:flex group-focus-visible/chip:flex group-has-[:focus-visible]/chip:flex">
        <div className="flex h-[20px] items-center rounded-sm border border-card-border bg-card shadow-card">{controls}</div>
      </div>
    </div>
  )
}

/** The chips of the price pane: the lines drawn over the price, then what is
 * switched on and not drawn. They run across and wrap, so four moving
 * averages are one line of a wide chart rather than four rows of a short one.
 * `onHeight` reports how much of the plot they cover, and the surface keeps
 * the candles out from under that. */
export function IndicatorLegend({ e, top = 4, onHeight }: { e: ChartEngine; top?: number; onHeight?: (h: number) => void }) {
  const rows = e.indicators.filter(i => indicatorDef(i.type).place === "overlay")
  // One map per line so the value at the cursor is a constant-time read;
  // built once per series change, not per mouse move.
  const lookups = useMemo(
    () => e.overlaySeries.map(s => ({ id: s.id, m: new Map(s.points.map(p => [p.t, p.v])) })),
    [e.overlaySeries])
  const box = useRef<HTMLDivElement>(null)
  const count = rows.length + e.undrawn.length
  // WHILE A CHIP IS POINTED AT, THE ROW'S HEIGHT IS NOT REPORTED. The chip
  // widens by its controls and, on a narrow chart, can push the last chip onto
  // a new line; the candles keep out from under whatever height is reported,
  // so reporting it would move the price on every hover.
  const held = useRef(false)
  const settle = useRef<() => void>(() => {})
  useLayoutEffect(() => {
    if (!onHeight) return
    const el = box.current
    if (!el) { onHeight(0); return }
    const report = () => { if (!held.current) onHeight(Math.round(el.getBoundingClientRect().height)) }
    settle.current = report
    report()
    const ro = new ResizeObserver(report)
    ro.observe(el)
    return () => ro.disconnect()
  }, [onHeight, count])
  if (!count) return null
  const at = (e.hovered ?? e.bars[e.bars.length - 1])?.t
  return (
    <div ref={box} className="absolute left-1 z-20 flex flex-wrap items-center gap-x-1 gap-y-[2px]"
         onMouseEnter={() => { held.current = true }}
         onMouseLeave={() => { held.current = false; settle.current() }}
         style={{ top, maxWidth: "calc(100% - 76px)" }}>
      {rows.map(ind => {
        const def = indicatorDef(ind.type)
        const lines = lookups.filter(l => l.id === ind.id)
        const label = indicatorLabel(ind)
        return (
          <Chip key={ind.id} color={ind.color ?? def.color} name={def.short} params={label.slice(def.short.length).trim()}
                dim={ind.hidden} note={ind.hidden ? "hidden" : undefined} label={`${def.label}, ${label}`}
                onDoubleClick={() => e.updateIndicator(ind.id, { hidden: !ind.hidden })}
                controls={<>
                  <button type="button" className={ctl} title={ind.hidden ? "Show" : "Hide"}
                    aria-label={ind.hidden ? `Show ${label}` : `Hide ${label}`}
                    onClick={() => e.updateIndicator(ind.id, { hidden: !ind.hidden })}>
                    {ind.hidden ? <EyeOff className={ICON} /> : <Eye className={ICON} />}
                  </button>
                  <button type="button" className={ctl} title="Settings" aria-label={`Settings for ${label}`}
                    onClick={() => e.setSettingsId(ind.id)}><Settings2 className={ICON} /></button>
                  <button type="button" className={`${ctl} hover:!text-loss`} title="Remove" aria-label={`Remove ${label}`}
                    onClick={() => e.removeIndicator(ind.id)}><X className={ICON} /></button>
                </>}>
            {/* A band's three figures read upper, middle, lower, as drawn. */}
            {!ind.hidden && lines.map((l, i) => {
              const v = at == null ? undefined : l.m.get(at)
              return v == null ? null : <span key={i} className="tnum shrink-0 text-foreground">{v.toFixed(2)}</span>
            })}
          </Chip>
        )
      })}
      {e.undrawn.map(({ ind, why }) => {
        const def = indicatorDef(ind.type)
        const label = indicatorLabel(ind)
        return (
          <Chip key={ind.id} color={ind.color ?? def.color} name={def.short} params={label.slice(def.short.length).trim()}
                dim note={why} label={`${def.label}, ${label}, ${why}`}
                controls={<>
                  {ind.hidden && (
                    <button type="button" className={ctl} title="Show" aria-label={`Show ${label}`}
                      onClick={() => e.updateIndicator(ind.id, { hidden: false })}><EyeOff className={ICON} /></button>
                  )}
                  <button type="button" className={ctl} title="Settings" aria-label={`Settings for ${label}`}
                    onClick={() => e.setSettingsId(ind.id)}><Settings2 className={ICON} /></button>
                  <button type="button" className={`${ctl} hover:!text-loss`} title="Remove" aria-label={`Remove ${label}`}
                    onClick={() => e.removeIndicator(ind.id)}><X className={ICON} /></button>
                </>} />
        )
      })}
    </div>
  )
}

/** The chip at the top-left of each pane under the price. Placed from the
 * same arithmetic the canvas stacks its panes with: the price takes what the
 * panes and the time axis leave, and each pane starts where the one above it
 * ends. */
export function PaneLegends({ e }: { e: ChartEngine }) {
  const maps = useMemo(
    () => e.stacked.map(p => p.series.map(s => new Map(s.points.map(pt => [pt.t, pt.v])))),
    [e.stacked])
  const at = (e.hovered ?? e.bars[e.bars.length - 1])?.t
  const panesH = e.stacked.reduce((n, p) => n + p.height, 0)
  let offset = Math.max(40, e.canvasHeight - AXIS_H - panesH)
  return (
    <>
      {e.stacked.map((pane, n) => {
        const top = offset
        offset += pane.height
        const ind = e.indicators.find(i => i.id === pane.id)
        if (!ind) return null                 // the volume band carries no legend
        const def = indicatorDef(ind.type)
        const label = indicatorLabel(ind)
        const fold = () => e.updateIndicator(ind.id, { folded: !ind.folded })
        return (
          <div key={pane.id} className="absolute left-1 z-20 flex" style={{ top: top + (pane.folded ? 3 : 2), maxWidth: "calc(100% - 76px)" }}>
            <Chip color={ind.color ?? def.color} name={def.short} params={label.slice(def.short.length).trim()}
                  label={`${def.label}, ${label}`} onDoubleClick={fold}
                  controls={<>
                    <button type="button" className={ctl} title={ind.folded ? "Unfold the pane" : "Fold to this line"}
                      aria-label={ind.folded ? `Unfold ${label}` : `Fold ${label} to one line`} onClick={fold}>
                      {ind.folded ? <ChevronsUpDown className={ICON} /> : <ChevronsDownUp className={ICON} />}
                    </button>
                    <button type="button" className={ctl} title="Settings" aria-label={`Settings for ${label}`}
                      onClick={() => e.setSettingsId(ind.id)}><Settings2 className={ICON} /></button>
                    <button type="button" className={`${ctl} hover:!text-loss`} title="Remove" aria-label={`Remove ${label}`}
                      onClick={() => e.removeIndicator(ind.id)}><X className={ICON} /></button>
                  </>}>
              {pane.series.map((ser, i) => {
                const v = at == null ? undefined : maps[n][i].get(at)
                if (v == null || !Number.isFinite(v)) return null
                const name = pane.names?.[i]
                // A histogram that reads by its sign takes the colour of its sign.
                const color = ser.kind === "histogram" && ser.signs && v < 0 ? (ser.downColor ?? ser.color) : ser.color
                return (
                  <span key={i} className="tnum flex shrink-0 items-baseline gap-1">
                    {name && <span className="text-muted-foreground">{name}</span>}
                    <span style={{ color }}>{paneAxisLabel(v, pane.compact)}</span>
                  </span>
                )
              })}
            </Chip>
          </div>
        )
      })}
    </>
  )
}

const swatches = [
  ...PALETTE,
  { id: "n800", css: "var(--n800)", label: "Dark grey" },
  { id: "n500", css: "var(--n500)", label: "Grey" },
  { id: "n300", css: "var(--n300)", label: "Light grey" },
]

/** Inputs, then style — theirs has the same two tabs; ours fits on one card.
 * Changes apply as they are made, so the chart is the preview. */
export function IndicatorSettings({ e }: { e: ChartEngine }) {
  const ind = e.settingsId ? e.indicators.find(i => i.id === e.settingsId) : undefined
  // Bumped when a default is set or forgotten: it lives in the browser's
  // store, not in state, and the buttons below have to notice it changed.
  const [, setTick] = useState(0)
  if (!ind) return null
  const def = indicatorDef(ind.type)
  // THE READER'S OWN DEFAULT FOR THIS TYPE (2026-12-11, the owner: "in chart,
  // no way to set default for diagrams" — lib/indicatorDefaults). "Set as
  // default" makes these inputs, this colour and this weight what a new one
  // starts as; Reset goes back to that, or to the built-in settings when no
  // default is set; "Forget" drops it.
  const saved = readIndicatorDefaults()[ind.type]
  const isDefault = isIndicatorDefault(ind)
  const color = ind.color ?? def.color
  const set = (patch: Partial<Indicator>) => e.updateIndicator(ind.id, patch)
  const setParam = (key: string, v: number) => set({ params: { ...ind.params, [key]: v } })
  const field = "h-[28px] w-[88px] border border-input bg-card px-2 text-body tnum text-foreground focus:border-accent focus:outline-none"
  return (
    <Dialog title={`${def.label} · ${indicatorLabel(ind)}`} onClose={() => e.setSettingsId(null)} maxWidth="max-w-[380px]">
      <div className="px-4 py-3">
        {def.params.length > 0 && (
          <>
            <div className="mb-1.5 text-label font-medium text-muted-foreground">Inputs</div>
            <div className="mb-3 flex flex-col gap-1.5">
              {def.params.map(p => (
                <label key={p.key} className="flex items-center justify-between gap-3 text-body">
                  <span>{p.label}</span>
                  <ParamField p={p} value={ind.params[p.key] ?? p.def} onCommit={v => setParam(p.key, v)} className={field} />
                </label>
              ))}
            </div>
          </>
        )}
        <div className="mb-1.5 text-label font-medium text-muted-foreground">Style</div>
        <div className="mb-2 flex items-center justify-between gap-3 text-body">
          <span>Colour</span>
          <span className="flex items-center gap-1">
            {swatches.map(s => (
              <button key={s.id} type="button" title={s.label} aria-label={s.label}
                onClick={() => set({ color: s.css })}
                className={`flex h-[20px] w-[20px] items-center justify-center rounded-sm ${color === s.css ? "bg-muted" : "hover:bg-muted"}`}>
                <span className="block h-[12px] w-[12px] rounded-full border border-border" style={{ background: s.css }} />
              </button>
            ))}
          </span>
        </div>
        <div className="mb-3 flex items-center justify-between gap-3 text-body">
          <span>Weight</span>
          <span className="flex items-center gap-1">
            {[1, 1.5, 2.5, 3.5].map(w => (
              <button key={w} type="button" title={`Width ${w}`} aria-label={`Width ${w}`}
                onClick={() => set({ width: w })}
                className={`flex h-[24px] w-[28px] items-center justify-center rounded-sm ${
                  (ind.width ?? OVERLAY_WIDTH) === w ? "bg-muted" : "hover:bg-muted"}`}>
                <span className="block w-[14px] bg-foreground" style={{ height: w }} />
              </button>
            ))}
          </span>
        </div>
        {saved && (
          <p className="mb-2 text-label leading-snug text-muted-foreground">
            A new {def.short} starts from your default{isDefault ? ", which is what this one is set to" : ""}.
          </p>
        )}
        <div className="flex items-center gap-1.5 border-t border-row-rule pt-3">
          <Btn title={saved ? "Back to your default for this indicator" : "Back to the built-in settings"}
            onClick={() => {
              const params: Record<string, number> = {}
              for (const p of def.params) params[p.key] = saved?.params[p.key] ?? p.def
              set({ params, color: saved?.color, width: saved?.width })
            }}>Reset</Btn>
          <Btn disabled={isDefault} title={`Every new ${def.short} starts with these inputs, this colour and this weight`}
            onClick={() => { saveIndicatorDefault(ind); setTick(n => n + 1) }}>
            {isDefault ? "Is the default" : "Set as default"}
          </Btn>
          {saved && (
            <Btn variant="ghost" title="Go back to the built-in settings for new ones"
              onClick={() => { forgetIndicatorDefault(ind.type); setTick(n => n + 1) }}>Forget</Btn>
          )}
          <span className="flex-1" />
          <Btn variant="accent" onClick={() => e.setSettingsId(null)}>Done</Btn>
        </div>
      </div>
    </Dialog>
  )
}

/** A number field that lets the reader CLEAR it on the way to a new value.
 * Bound straight to the parameter, an emptied field read as 0, clamped to
 * the minimum, and typing 50 produced 15 then 150. The draft is the field's
 * own; the parameter takes the value on blur or Enter, snapped to its step
 * and bounds (a length is a whole number). */
function ParamField({ p, value, onCommit, className }: {
  p: ParamDef; value: number; onCommit: (v: number) => void; className: string
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const commit = () => {
    if (draft == null) return
    const v = Number(draft)
    if (draft.trim() !== "" && Number.isFinite(v)) onCommit(quantizeParam(p, v))
    setDraft(null)
  }
  return (
    <input type="number" value={draft ?? value}
      min={p.min} max={p.max} step={p.step ?? 1}
      onChange={ev => setDraft(ev.target.value)}
      onBlur={commit}
      onKeyDown={ev => { if (ev.key === "Enter") { ev.preventDefault(); commit() } }}
      className={className} />
  )
}
