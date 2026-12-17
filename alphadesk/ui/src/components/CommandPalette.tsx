import { useEffect, useMemo, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import { Search, Sparkles } from "lucide-react"
import { cn } from "@/lib/utils"
import { useBoardSymbols } from "@/lib/boardSymbols"
import { useUserKeys } from "@/lib/queries"
import { openAskDesk } from "@/components/AskDeskDrawer"

type Hit = { symbol: string; name: string; exchange?: string; asset_class?: string }

/** FIND BUTTON & ⌘K PALETTE IN THE TERMINAL (2026-12-13, the owner: "add the
 * find buttom we see in top in live website too").
 *
 * Matches the Next copy's CommandPalette: one list of pages (matched locally)
 * followed by symbols from `/api/search` (SEC-backed), navigated with arrows
 * and Enter. Picking a symbol appends it to the board and opens `/chart` on
 * the whole board so existing chips are kept. Focus returns to whichever
 * element opened the palette when it closes. */
const PAGES: { label: string; path: string; words?: string }[] = [
  { label: "Markets", path: "/markets", words: "chart quote movers news board" },
  { label: "Radar", path: "/radar", words: "movers halts gainers losers why moving tape" },
  { label: "Catalysts", path: "/catalysts", words: "breaking filings 8-k 6-k 13d dilution offering wire halts early" },
  { label: "Chart", path: "/chart", words: "candles drawings" },
  { label: "News", path: "/news", words: "headlines stories search" },
  { label: "Earnings", path: "/earnings", words: "results calendar quarter" },
  { label: "Calendars", path: "/calendars", words: "dividends splits ipos government" },
  { label: "Filings", path: "/filings", words: "sec 8-k 10-q edgar" },
  { label: "Profile", path: "/profile", words: "company officers ten-k business" },
  { label: "Analysis", path: "/analysis", words: "analysts targets insider filed" },
  { label: "Sectors", path: "/sectors", words: "spdr breadth map" },
  { label: "Options", path: "/options", words: "chain flow expiries" },
  { label: "Portfolio", path: "/portfolio", words: "watchlist board symbols compare side by side" },
  { label: "Posts", path: "/posts", words: "social truth" },
  { label: "Account", path: "/account", words: "keys vendor connect" },
  { label: "Agent access", path: "/agent-access", words: "mcp token connector" },
]

type Item =
  | { kind: "page"; label: string; path: string }
  | { kind: "symbol"; label: string; name: string; path: string }
  | { kind: "ask"; label: string; question: string }

export function CommandPalette() {
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState("")
  const [hits, setHits] = useState<Hit[]>([])
  const [at, setAt] = useState(0)
  const field = useRef<HTMLInputElement>(null)
  const opener = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault()
        setOpen(o => {
          if (!o) opener.current = document.activeElement as HTMLElement | null
          return !o
        })
      }
      if (e.key === "Escape") setOpen(false)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [])

  useEffect(() => {
    if (open) setTimeout(() => field.current?.focus(), 10)
    else {
      setQ(""); setHits([]); setAt(0)
      opener.current?.focus?.()
    }
  }, [open])

  useEffect(() => {
    if (!q.trim()) { setHits([]); return }
    const t = setTimeout(() => {
      fetch(`/api/search?q=${encodeURIComponent(q)}&limit=8`).then(r => (r.ok ? r.json() : null))
        .then(d => setHits(d?.results ?? [])).catch(() => {})
    }, 130)
    return () => clearTimeout(t)
  }, [q])

  const pages = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const ranked = PAGES.filter(p => !needle || `${p.label} ${p.path} ${p.words ?? ""}`.toLowerCase().includes(needle))
    return ranked.sort((a, b) => Number(!a.label.toLowerCase().startsWith(needle)) - Number(!b.label.toLowerCase().startsWith(needle))).slice(0, 6)
  }, [q])

  const items: Item[] = useMemo(() => {
    const trimmed = q.trim()
    const base: Item[] = [
      ...pages.map(p => ({ kind: "page" as const, label: p.label, path: p.path })),
      ...hits.map(h => ({ kind: "symbol" as const, label: h.symbol, name: h.name, path: `/chart?symbol=${h.symbol}` })),
    ]
    if (aiOn && trimmed.length >= 3) {
      const askItem: Item = { kind: "ask", label: `Ask AlphaDesk: ${trimmed}`, question: trimmed }
      // When the query looks like a natural-language question (has a space or '?'), put Ask first!
      if (trimmed.includes(" ") || trimmed.includes("?")) return [askItem, ...base]
      return [...base, askItem]
    }
    return base
  }, [pages, hits, q, aiOn])

  useEffect(() => { setAt(0) }, [q, hits.length])

  if (!open) return null
  return <Open q={q} setQ={setQ} items={items} at={at} setAt={setAt} field={field} close={() => setOpen(false)} />
}

function Open({ q, setQ, items, at, setAt, field, close }: {
  q: string; setQ: (v: string) => void
  items: Item[]; at: number; setAt: React.Dispatch<React.SetStateAction<number>>
  field: React.RefObject<HTMLInputElement | null>; close: () => void
}) {
  const navigate = useNavigate()
  const { symbols, add } = useBoardSymbols()

  const go = (it: Item | undefined) => {
    if (!it) return
    close()
    if (it.kind === "ask") { openAskDesk(it.question); return }
    if (it.kind !== "symbol") { navigate(it.path); return }
    add(it.label)
    const next = symbols.includes(it.label) ? symbols : [...symbols, it.label]
    const board = new URLSearchParams({ symbols: next.join(","), symbol: it.label })
    navigate(`/chart?${board}`)
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/25 pt-[14vh]" onClick={close}>
      <div className="pop-in w-[580px] max-w-[calc(100vw-24px)] overflow-hidden rounded-xl border border-card-border bg-card shadow-card" onClick={e => e.stopPropagation()}>
        <div className="flex items-center gap-2 border-b border-card-border px-3">
          <Search size={14} strokeWidth={1.5} className="text-muted-foreground" />
          <input ref={field} value={q}
            onChange={e => setQ(e.target.value)}
            onKeyDown={e => {
              if (e.key === "ArrowDown") { e.preventDefault(); setAt(a => Math.min(items.length - 1, a + 1)) }
              if (e.key === "ArrowUp") { e.preventDefault(); setAt(a => Math.max(0, a - 1)) }
              if (e.key === "Enter") { e.preventDefault(); go(items[at]) }
            }}
            placeholder="A page, a symbol, or ask a question"
            aria-label="Go to a page, a symbol, or ask a question"
            className="h-11 w-full bg-transparent text-body outline-none placeholder:text-muted-foreground" />
          <kbd className="rounded-xs border border-border px-1 text-label text-muted-foreground">esc</kbd>
        </div>
        <div className="max-h-[360px] overflow-y-auto p-1">
          {items.map((it, i) => (
            <button key={`${it.kind}-${it.label}-${i}`} type="button" onMouseEnter={() => setAt(i)} onClick={() => go(it)}
              className={cn("flex w-full items-baseline gap-2 rounded-md px-2 py-1.5 text-left text-caption", i === at && "bg-surface")}>
              <span className={cn("shrink-0",
                it.kind === "symbol" ? "w-16 font-semibold"
                  : it.kind === "ask" ? "inline-flex w-16 items-center gap-1 text-label font-semibold uppercase tracking-caps text-accent-700"
                  : "w-16 text-label uppercase tracking-caps text-muted-foreground")}>
                {it.kind === "symbol" ? it.label
                  : it.kind === "ask" ? <><Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />Ask</>
                  : "page"}
              </span>
              <span className="truncate">{it.kind === "symbol" ? it.name : it.kind === "ask" ? it.question : it.label}</span>
            </button>
          ))}
          {!items.length && (
            <p className="px-2 py-2 text-caption text-muted-foreground">Nothing matches “{q}”.</p>
          )}
        </div>
        <div className="border-t border-card-border px-3 py-1 text-label text-muted-foreground">
          Every page, then the SEC&apos;s own list of symbols · Enter opens · a symbol joins the board
        </div>
      </div>
    </div>
  )
}
