import "@/widgets/builtin"
import "@/widgets/chart"
import "@/widgets/market"
import "@/widgets/external"
import "@/widgets/more"
import "@/widgets/desk"
import { useEffect, useMemo, useRef, useState } from "react"
import { useLocation, useNavigate, useParams } from "react-router-dom"
import { BoardEditor } from "@/components/BoardEditor"
import { Collage } from "@/components/Collage"
import { Empty, OverflowMenu, TileSlot, Widget, btnCls } from "@/components/terminal"
import { usePageLayout } from "@/lib/boardLayout"
import { serializeLayout } from "@/lib/layoutEntries"
import { useMyViews, type MyViewsApi } from "@/lib/customViews"
import { WidgetLibraryDialog } from "@/components/WidgetLibrary"
import { widgets } from "@/widgets/registry"

/** One reader-created view: any registered tile, in any order, at any width —
 * the same composition machinery as every built-in tab, under the page key
 * `view:<id>`. This page adds the identity chrome (rename, clone, delete)
 * and, signed in, the account sync: the browser's working copy is seeded
 * from the server row on open, and edits save back debounced — so the same
 * view greets you on the next device.
 */

function NameBar({ id, name, mine, onEditWidgets, saveState }: {
  id: string
  name: string
  mine: MyViewsApi
  onEditWidgets: () => void
  saveState: string
}) {
  const navigate = useNavigate()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(name)

  const commit = () => {
    mine.rename(id, draft)
    setEditing(false)
  }

  return (
    <div className="flex items-center gap-2 px-4 pt-3">
      {editing ? (
        <input
          autoFocus
          value={draft}
          onChange={e => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={e => {
            if (e.key === "Enter") commit()
            if (e.key === "Escape") setEditing(false)
          }}
          className="h-[28px] border border-border bg-card px-2 text-emph font-bold focus:border-accent focus:outline-none"
        />
      ) : (
        <button
          type="button"
          onClick={() => { setDraft(name); setEditing(true) }}
          title="Rename this view"
          className="text-emph font-bold tracking-ticker hover:text-accent"
        >
          {name}
        </button>
      )}
      <span className="text-label font-medium text-muted-foreground">
        {saveState}
      </span>
      <div className="min-w-0 flex-1" />
      <button
        type="button"
        onClick={onEditWidgets}
        className={btnCls({})}
      >
        Widgets
      </button>
      <OverflowMenu
        label="View actions"
        items={[
          { label: "Rename", onPick: () => { setDraft(name); setEditing(true) } },
          { label: "Clone", onPick: () => { void mine.clone(id).then(next => { if (next) navigate(`/views/${next}`) }) } },
          { label: "Delete", danger: true, onPick: () => { mine.remove(id); navigate("/markets") } },
        ]}
      />
    </div>
  )
}

function Board({ viewId, viewName, mine, editorOpen, onEditorOpenChange, libraryOpen, onLibraryClose, onSaveState }: {
  viewId: string
  viewName: string
  mine: MyViewsApi
  editorOpen: boolean
  onEditorOpenChange: (open: boolean) => void
  libraryOpen: boolean
  onLibraryClose: () => void
  onSaveState: (s: string) => void
}) {
  const layout = usePageLayout(`view:${viewId}`, widgets(), { addNew: false })
  // A VIEW'S DEFAULT IS ONE THE READER NAMED (2026-09-29). Its `layout` is
  // written on every arrangement, so it can never be returned to; this is set
  // only by the Set as default gesture, and until there is one the board
  // offers no reset at all rather than a reset that means "show everything".
  const baseline = mine.baselineOf(viewId)

  // Save the composition back to the account, debounced while editing and
  // FLUSHED on unmount and on the editor's Save — a navigation inside the
  // debounce window must never lose the change (it once did).
  // THE CANONICAL SERIALISER, not a copy of it (2026-09-29). This was a
  // hand-rolled duplicate of serializeLayout that knew about spans and
  // places, so when heights arrived it silently dropped them: a height set
  // inside a view survived until you navigated, and was gone when you came
  // back. Anything the layout format gains from here on travels with a view
  // because this no longer has its own opinion about the format.
  const serialized = useMemo(
    () => serializeLayout(
      layout.items.map(({ def, span, align, height, box }) => ({ id: def.id, span, align, height, box })),
      layout.all, false),
    [layout.items, layout.all],
  )
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const pending = useRef<string | null>(null)
  const flush = () => {
    if (timer.current) clearTimeout(timer.current)
    if (pending.current != null) {
      mine.saveLayout(viewId, pending.current)
      pending.current = null
    }
    onSaveState(mine.serverBacked ? "saved to your account" : "saved in this browser")
  }
  const flushRef = useRef(flush)
  flushRef.current = flush
  useEffect(() => {
    if (!mine.serverBacked || !layout.isCustom) return
    pending.current = serialized
    onSaveState("saving…")
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => flushRef.current(), 800)
    return () => { if (timer.current) clearTimeout(timer.current) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [serialized, viewId, mine.serverBacked])
  useEffect(() => () => flushRef.current(), [])   // unmount = flush

  return (
    <>
      {libraryOpen && (
        <WidgetLibraryDialog
          title={`${viewName} — widgets`}
          submitLabel="Save"
          initialIds={layout.items.map(i => i.def.id)}
          onClose={onLibraryClose}
          onSubmit={(_name, ids) => {
            layout.applyIds(ids)
            onLibraryClose()
            // Membership changed: don't let a quick navigation lose it.
            setTimeout(() => flushRef.current(), 0)
          }}
        />
      )}
      <div className="px-4 pt-2">
        <BoardEditor
          layout={layout}
          showReset={!!baseline}
          resetLabel="Reset to my default"
          // NOT the shared reset, which clears the layout — for a view that
          // means "no layout", and the board renders every registered widget.
          onReset={baseline ? () => layout.restore(baseline) : undefined}
          onSetDefault={() => mine.saveBaseline(viewId, serialized)}
          open={editorOpen}
          onOpenChange={v => { if (!v) flushRef.current(); onEditorOpenChange(v) }}
          doneLabel="Save"
        />
      </div>
      <Collage layout={layout} className="!pt-0">
        {layout.items.map(({ def, span, align, height, box }) => {
          const W = def.component
          return (
            <TileSlot key={def.id} id={def.id} box={box} span={span} align={align} height={height}>
              <W />
            </TileSlot>
          )
        })}
      </Collage>
    </>
  )
}

export default function CustomViewPage() {
  const { viewId } = useParams()
  // Arriving from the create flow (the widget library), the spacing step
  // follows immediately: the editor starts open. The Widgets button reopens
  // it any time after.
  const composing = !!(useLocation().state as { compose?: boolean } | null)?.compose
  const [editorOpen, setEditorOpen] = useState(composing)
  const [libraryOpen, setLibraryOpen] = useState(false)
  const [saveState, setSaveState] = useState("")
  const mine = useMyViews()
  const view = mine.views.find(v => v.id === viewId) ?? null

  /** ONE DURABLE COPY OF A VIEW'S BOARD, AND ONE READER OF IT (2026-09-29,
   * the owner: "changing tabs reverts the changes made in customize board").
   *
   * A view's arrangement was held on the account TWICE — in the view's own
   * row and in the per-page board store every other tab uses — written by two
   * separate debounces, and READ in a fixed order on arrival with no
   * comparison between them: this effect copied the view's row over the
   * browser's working store on every bare arrival, before the board mounted.
   * Whenever the two server copies disagreed by even one edit, arriving at
   * the view threw the newer arrangement away; and because the browser's
   * stamp still said the reader had just arranged something, the board sync
   * then decided the browser was ahead and PUSHED the stale layout up over
   * the good row. Two copies of one fact, read newest-last instead of
   * newest-first, is the whole fault.
   *
   * There is one reader now. The board's own store keeps the working copy and
   * the per-page account row is its durable copy, reconciled by the rule
   * every other tab already uses — the LATER ARRANGEMENT WINS, by stamp
   * (lib/boardSync), which also covers the case this seeding existed for: a
   * device that has never opened the view holds nothing, so the account's row
   * is adopted. The view's own row is still WRITTEN, because a clone copies
   * it and a view created elsewhere needs a starting board; it is no longer
   * consulted while the reader is on the view.
   *
   * It could not be reproduced on an open instance, which is the reason it
   * survived: with sign-in off there is no account, so the view's row does
   * not exist and the seeding this replaces never did anything. Reproduce it
   * signed in.
   *
   * The board no longer waits for a seeding pass either: it mounts as soon as
   * the view list is known, which the guard below already requires. A view
   * just created has its board written to the working store before the
   * navigation, so there is nothing to wait for.
   */

  if (!mine.ready) return null

  if (!view) {
    return (
      <div className="collage">
        <Widget span={12} title="My views">
          <Empty>
            This view doesn't exist{mine.serverBacked ? " on your account" : " in this browser"} —
            create one with the + beside My Views in the rail.
          </Empty>
        </Widget>
      </div>
    )
  }

  return (
    <>
      <NameBar id={view.id} name={view.name} mine={mine}
               onEditWidgets={() => setLibraryOpen(true)}
               saveState={saveState || (mine.serverBacked ? "my view · synced to your account" : "my view · this browser")} />
      <Board viewId={view.id} viewName={view.name} mine={mine} editorOpen={editorOpen}
             onEditorOpenChange={setEditorOpen}
             libraryOpen={libraryOpen} onLibraryClose={() => setLibraryOpen(false)}
             onSaveState={setSaveState} />
    </>
  )
}
