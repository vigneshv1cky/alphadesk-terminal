import { useMemo, useState } from "react"
import { useNavigate } from "react-router-dom"
import { useQuery } from "@tanstack/react-query"
import { ExternalLink, RefreshCw, ShieldCheck, Sparkles, X } from "lucide-react"
import { api, on, type BreakingCatalystRow, type MoverBrief } from "@/lib/api"
import { useBoardSymbols } from "@/lib/boardSymbols"
import { useUserKeys } from "@/lib/queries"
import { newsTime } from "@/lib/newsClock"
import { AiAuditLogPanel } from "@/components/AiAuditLogPanel"
import { QueryFailure } from "@/components/KeyPrompt"
import { SymbolNews } from "@/components/SymbolNews"
import { MarketChart } from "@/widgets/chart"
import { Btn, Empty, Widget, fieldCls } from "@/components/terminal"
import { cn } from "@/lib/utils"

/** BREAKING CATALYSTS (/catalysts, 2026-12-17, the owner): event-first,
 * read-only chronological stream of fresh SEC EDGAR filings (8-K, 6-K, 13D,
 * 424B5/S-3/S-1 offerings), breaking wire news, and live Nasdaq halts paired
 * with each stock's live quote and intraday % move so far. Zero trading, zero
 * scoring/ranking, zero buy/sell advice. */

type FeedFilter = "all" | "early" | "filing" | "wire" | "dilution"

function fmtPrice(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—"
  if (Math.abs(v) >= 1000) return v.toLocaleString("en-US", { maximumFractionDigits: 2 })
  if (Math.abs(v) >= 1) return v.toFixed(2)
  return v.toFixed(4)
}

function fmtPct(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—"
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`
}

function ageLabel(iso: string): string {
  const ms = Date.now() - Date.parse(iso)
  if (!Number.isFinite(ms) || ms < 0) return "just now"
  const m = Math.floor(ms / 60_000)
  if (m < 1) return "just now"
  if (m < 60) return `${m}m ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.floor(h / 24)}d ago`
}

function tagBadgeCls(row: BreakingCatalystRow): string {
  if (row.event_kind === "halt") return "bg-accent text-background border-accent font-bold"
  if (row.dilution) return "border-loss/40 bg-loss/15 text-loss font-semibold"
  if (row.event_kind === "filing") return "border-accent/30 bg-accent/10 text-accent-700 font-semibold"
  return "border-border bg-panel text-muted-foreground font-medium"
}

export default function CatalystsPage() {
  const navigate = useNavigate()
  const { symbols, add } = useBoardSymbols()
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)

  const [filter, setFilter] = useState<FeedFilter>("all")
  const [query, setQuery] = useState("")
  const [showLogs, setShowLogs] = useState(false)
  const [pickedId, setPickedId] = useState<string | null>(null)
  const [briefs, setBriefs] = useState<Record<string, MoverBrief>>({})
  const [loadingSyms, setLoadingSyms] = useState<Record<string, boolean>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})

  const feed = useQuery({
    queryKey: ["breaking-catalysts", 80],
    queryFn: ({ signal }) => on(signal).breakingCatalysts(80),
    refetchInterval: q => ((q.state.data?.auto_brief?.queued ?? 0) > 0 ? 5_000 : 30_000),
    refetchIntervalInBackground: true,
    staleTime: 4_000,
    retry: false,
  })

  const allRows = useMemo(() => feed.data?.rows ?? [], [feed.data])
  const briefFor = (row: BreakingCatalystRow): MoverBrief | null => briefs[row.symbol] ?? row.brief ?? null

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return allRows.filter(r => {
      if (filter === "early" && !r.early_move) return false
      if (filter === "filing" && r.event_kind !== "filing") return false
      if (filter === "wire" && r.event_kind !== "wire") return false
      if (filter === "dilution" && !r.dilution) return false
      if (needle) {
        const b = briefs[r.symbol] ?? r.brief
        const blob = `${r.symbol} ${r.name ?? ""} ${r.title} ${r.tag} ${r.source} ${b?.summary ?? ""}`.toLowerCase()
        if (!blob.includes(needle)) return false
      }
      return true
    })
  }, [allRows, filter, query, briefs])

  const picked = useMemo(
    () => (pickedId ? filtered.find(r => r.id === pickedId) ?? allRows.find(r => r.id === pickedId) ?? null : null),
    [pickedId, filtered, allRows],
  )

  const runWhy = async (row: BreakingCatalystRow) => {
    const sym = row.symbol
    setLoadingSyms(s => ({ ...s, [sym]: true }))
    setErrors(e => { const n = { ...e }; delete n[sym]; return n })
    try {
      const kind = row.event_kind === "halt" ? "halt"
        : (row.change_pct ?? 0) >= 0 ? "gainer" : "loser"
      const res = await api.whyMoving(sym, {
        kind,
        change_pct: row.change_pct ?? null,
        halt_code: row.halt_code ?? null,
        halt_reason: row.halt_reason ?? null,
      })
      setBriefs(b => ({ ...b, [sym]: res }))
    } catch (err) {
      setErrors(e => ({ ...e, [sym]: String((err as Error)?.message ?? err) }))
    } finally {
      setLoadingSyms(s => ({ ...s, [sym]: false }))
    }
  }

  const openOnChart = (sym: string) => {
    add(sym)
    const next = symbols.includes(sym) ? symbols : [...symbols, sym]
    navigate(`/chart?${new URLSearchParams({ symbols: next.join(","), symbol: sym })}`)
  }

  const counts = feed.data?.counts ?? { total: 0, early: 0, filings: 0, wire: 0, dilution: 0 }

  return (
    <div className="px-2.5 pb-4 pt-2 sm:px-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h1 className="text-emph font-bold tracking-tight">Catalysts</h1>
        {aiOn && (
          <Btn size="sm" variant={showLogs ? "strong" : "default"} onClick={() => setShowLogs(v => !v)}>
            <ShieldCheck className="h-[12px] w-[12px]" aria-hidden="true" />
            {showLogs ? "Hide AI logs" : "AI logs"}
          </Btn>
        )}
      </div>
      {showLogs && (
        <div className="collage !pt-0 mb-2.5">
          <AiAuditLogPanel />
        </div>
      )}
      <div className="collage !pt-0">
        <Widget
          span={picked ? 7 : 12}
          title="Breaking catalysts"
          subtitle={feed.data
            ? `${filtered.length} events, newest first · SEC filings & wire releases · updated ${newsTime(feed.data.updated_at)}${(feed.data.auto_brief?.queued ?? 0) > 0 ? ` · auto-briefing ${feed.data.auto_brief?.queued}` : ""}`
            : "watching fresh SEC filings and wire releases as they land"}
          scroll="calc(100vh - 217px)"
          toolbarWraps
          toolbar={(
            <>
              <div className="inline-flex flex-wrap items-center gap-1">
                {([
                  ["all", `All · ${counts.total}`],
                  ["early", `Early (<5%) · ${counts.early}`],
                  ["filing", `SEC Filings · ${counts.filings}`],
                  ["wire", `Wire · ${counts.wire}`],
                  ...(counts.dilution > 0 ? [["dilution", `Dilution · ${counts.dilution}`] as [FeedFilter, string]] : []),
                ] as [FeedFilter, string][]).map(([id, label]) => (
                  <Btn key={id} variant="ghost" active={filter === id} onClick={() => setFilter(id)}>
                    {label}
                  </Btn>
                ))}
              </div>
              <input
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder="Filter ticker, form or headline"
                aria-label="Filter catalysts"
                className={`${fieldCls} w-52`}
              />
              <Btn size="md" variant="ghost" disabled={feed.isFetching} onClick={() => void feed.refetch()}
                   className="ml-auto" title="Refresh breaking catalysts">
                <RefreshCw className={cn("h-[12px] w-[12px]", feed.isFetching && "animate-spin")} aria-hidden="true" />
                Refresh
              </Btn>
            </>
          )}
        >
          {feed.isPending && !feed.data ? (
            <Empty>loading breaking filings, wire releases and halts</Empty>
          ) : feed.isError ? (
            <QueryFailure error={feed.error}>could not load catalysts</QueryFailure>
          ) : filtered.length === 0 ? (
            <Empty>No catalysts match the current filter.</Empty>
          ) : (
            <div className="divide-y divide-row-rule">
              {filtered.map(r => {
                const selected = pickedId === r.id
                const b = briefFor(r)
                const busy = !!loadingSyms[r.symbol]
                const err = errors[r.symbol]
                const up = (r.change_pct ?? 0) >= 0
                return (
                  <div
                    key={r.id}
                    role="button"
                    tabIndex={0}
                    onClick={() => setPickedId(selected ? null : r.id)}
                    onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setPickedId(selected ? null : r.id) } }}
                    className={cn(
                      "flex flex-col gap-1.5 px-3 py-2.5 text-left transition-colors hover:bg-foreground/5 cursor-pointer",
                      selected && "bg-row-selected",
                      r.event_kind === "halt" && "shadow-[inset_3px_0_0_var(--accent)]",
                    )}
                  >
                    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                      <span className="tnum shrink-0 text-label font-medium text-muted-foreground" title={newsTime(r.at)}>
                        {ageLabel(r.at)}
                      </span>
                      <span className="text-body font-bold tracking-ticker text-foreground">{r.symbol}</span>
                      <span className={cn("shrink-0 rounded-xs border px-1.5 py-0.5 text-label", tagBadgeCls(r))}>
                        {r.tag}
                      </span>
                      {r.early_move && (
                        <span
                          title="Stock has moved less than 5% so far today"
                          className="shrink-0 rounded-xs border border-gain/30 bg-gain/15 px-1.5 py-0.5 text-label font-semibold text-gain"
                        >
                          Early
                        </span>
                      )}
                      <span className="min-w-0 flex-1 truncate text-caption text-muted-foreground">{r.name}</span>
                      {(r.price != null || r.change_pct != null) && (
                        <>
                          <span className="tnum text-body font-semibold text-foreground">{fmtPrice(r.price)}</span>
                          <span className={cn("tnum w-[72px] text-right text-body font-bold",
                            r.change_pct == null ? "text-muted-foreground" : up ? "text-gain" : "text-loss")}>
                            {fmtPct(r.change_pct)}
                          </span>
                        </>
                      )}
                      {aiOn && (
                        <Btn
                          size="sm"
                          variant={b ? "default" : "strong"}
                          disabled={busy}
                          onClick={e => { e.stopPropagation(); void runWhy(r) }}
                          title="Summarize this filing or release in plain English"
                        >
                          <Sparkles className="h-[10px] w-[10px]" aria-hidden="true" />
                          {busy ? "Checking" : b ? "Refresh" : "Why?"}
                        </Btn>
                      )}
                    </div>

                    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-body leading-[1.45]">
                      <span className="shrink-0 text-caption font-medium text-accent-700">{r.source}</span>
                      <span className="shrink-0 text-caption text-muted-foreground">{newsTime(r.at)}</span>
                      {r.url ? (
                        <a
                          href={r.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={e => e.stopPropagation()}
                          className="min-w-0 flex-1 font-medium text-foreground hover:text-accent-700 hover:underline"
                        >
                          {r.title} ↗
                        </a>
                      ) : (
                        <span className="min-w-0 flex-1 font-medium text-foreground">{r.title}</span>
                      )}
                    </div>

                    {b && (
                      <div className="text-body leading-[1.45] text-muted-foreground">
                        <span className="mr-1.5 text-label font-semibold text-accent-700">AI</span>
                        <span className="text-foreground">{b.summary}</span>
                      </div>
                    )}
                    {err && <p className="text-label text-loss">{err}</p>}
                  </div>
                )
              })}
            </div>
          )}
        </Widget>

        {picked && (() => {
          const b = briefFor(picked)
          const busy = !!loadingSyms[picked.symbol]
          const srcMap = new Map((b?.sources ?? []).map(s => [s.id, s]))
          return (
            <Widget
              span={5}
              symbol={picked.symbol}
              title="Catalyst detail"
              subtitle={picked.name ?? undefined}
              scroll="calc(100vh - 217px)"
              actions={(
                <div className="flex items-center gap-1.5">
                  <Btn size="sm" variant="strong" onClick={() => openOnChart(picked.symbol)}>
                    Open chart <ExternalLink className="h-[11px] w-[11px]" aria-hidden="true" />
                  </Btn>
                  <Btn size="sm" onClick={() => add(picked.symbol)}>Add to board</Btn>
                  <button type="button" aria-label="Close detail" onClick={() => setPickedId(null)}
                          className="ml-1 text-muted-foreground hover:text-foreground">
                    <X className="h-[14px] w-[14px]" aria-hidden="true" />
                  </button>
                </div>
              )}
            >
              <div className="space-y-3 p-3">
                <div className="rounded-md border border-card-border bg-panel p-3.5 text-body">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <span className="text-body font-semibold text-foreground">{picked.symbol} · {picked.tag}</span>
                    {aiOn && (
                      <Btn size="sm" variant="strong" disabled={busy} onClick={() => void runWhy(picked)}>
                        <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
                        {busy ? "Checking" : b ? "Refresh brief" : "Explain catalyst"}
                      </Btn>
                    )}
                  </div>
                  <p className="mb-2 text-caption text-muted-foreground">
                    {picked.source} · {newsTime(picked.at)}
                    {picked.url && (
                      <a href={picked.url} target="_blank" rel="noopener noreferrer"
                         className="ml-2 font-semibold text-accent-700 hover:underline">
                        Open source ↗
                      </a>
                    )}
                  </p>
                  {b ? (
                    <>
                      <p className="text-body leading-[1.55] text-foreground">{b.summary}</p>
                      {b.timing && (
                        <p className="mt-1.5 rounded-sm bg-card px-2.5 py-1.5 text-body leading-[1.5] text-muted-foreground">
                          <span className="font-semibold text-foreground">Timing:</span> {b.timing}
                        </p>
                      )}
                      {b.why_direction && (
                        <p className="mt-2 rounded-sm bg-card px-2.5 py-2 text-body leading-[1.5] text-muted-foreground">
                          <span className="font-semibold text-foreground">Why this moves it:</span> {b.why_direction}
                        </p>
                      )}
                      {b.bullets.length > 0 && (
                        <ul className="mt-2.5 list-disc space-y-1.5 pl-4 text-body leading-[1.5] text-foreground">
                          {b.bullets.map((bl, idx) => (
                            <li key={idx}>
                              <span>{bl.text}</span>
                              {bl.source_ids.map(sid => {
                                const src = srcMap.get(sid)
                                if (!src) return null
                                return src.url ? (
                                  <a key={sid} href={src.url} target="_blank" rel="noopener noreferrer"
                                     title={`${src.title} (${src.at})`}
                                     className="ml-1 inline-block text-caption font-semibold text-accent-700 hover:underline">
                                    [{src.label}]
                                  </a>
                                ) : (
                                  <span key={sid} className="ml-1 text-caption text-muted-foreground">[{src.label}]</span>
                                )
                              })}
                            </li>
                          ))}
                        </ul>
                      )}
                    </>
                  ) : (
                    <p className="text-body text-muted-foreground">
                      {picked.title}
                    </p>
                  )}
                </div>

                <div>
                  <MarketChart span={12} symbol={picked.symbol} />
                </div>

                <div className="rounded-md border border-card-border bg-card">
                  <div className="border-b border-row-rule px-3 py-2 text-label font-semibold text-muted-foreground">
                    Recent headlines for {picked.symbol}
                  </div>
                  <SymbolNews symbol={picked.symbol} framed={false} />
                </div>
              </div>
            </Widget>
          )
        })()}
      </div>
    </div>
  )
}
