import { useEffect, useMemo, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { ExternalLink, RefreshCw, ShieldCheck, Sparkles, X } from "lucide-react"
import { api, on, type MoverBrief, type RadarRow } from "@/lib/api"
import { useBoardSymbols } from "@/lib/boardSymbols"
import { useLiveEnabled } from "@/lib/liveState"
import { watch } from "@/lib/liveStream"
import { useUserKeys } from "@/lib/queries"
import { newsTime } from "@/lib/newsClock"
import { AiAuditLogPanel } from "@/components/AiAuditLogPanel"
import { QueryFailure } from "@/components/KeyPrompt"
import { SymbolNews } from "@/components/SymbolNews"
import { MarketChart } from "@/widgets/chart"
import { Btn, Empty, Widget, fieldCls } from "@/components/terminal"
import { cn } from "@/lib/utils"

/** LIVE CATALYST RADAR (2026-12-13, the owner: "watches all top gainers,
 * losers, halts for different kinds of movers, and the focus is to capture
 * whats happening why its moving asap").
 *
 * One unified view over Halts + Gainers + Losers across Stocks, ETFs, Crypto,
 * Currencies and Commodities. Each row immediately displays its newest stored
 * headline, latest 48h SEC filing, and any already-cached AI brief with zero
 * AI calls on load. Per-row "Why?" and deliberate "Brief top 10" trigger
 * grounded multi-asset briefs on demand (never unattended background calls). */

type KindFilter = "all" | "halt" | "gainer" | "loser" | "dilution"

function catalystPill(tag: string | null | undefined): { label: string; cls: string } | null {
  if (tag === "catalyst") return { label: "Fresh catalyst", cls: "border-gain/30 bg-gain/15 text-gain" }
  if (tag === "filing") return { label: "SEC filing", cls: "border-accent/30 bg-accent/10 text-accent-700" }
  if (tag === "no_news") return { label: "No fresh news", cls: "border-border bg-foreground/5 text-muted-foreground" }
  return null
}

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

function fmtMoney(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v) || v <= 0) return "—"
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`
  if (v >= 1e6) return `$${(v / 1e6).toFixed(1)}M`
  if (v >= 1e3) return `$${(v / 1e3).toFixed(0)}K`
  return `$${v.toFixed(0)}`
}

/** Format a Nasdaq halt timestamp cleanly (ISO stamps become "Dec 13 · 9:52 AM ET"
 * instead of raw "2026-10-27T09:52:57"; plain HH:MM:SS passes through). */
function fmtHaltTime(raw: string | null | undefined): string {
  if (!raw) return ""
  const s = raw.trim()
  if (/^\d{4}-\d{2}-\d{2}T/.test(s)) {
    // Nasdaq halt RSS timestamps are already New York local time when tz-less.
    const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(s) ? s : `${s}-05:00`
    return newsTime(normalized) || s
  }
  return s
}

export default function RadarPage() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const live = useLiveEnabled()
  const { symbols, add } = useBoardSymbols()
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)

  const [kind, setKind] = useState<KindFilter>("all")
  const [query, setQuery] = useState("")
  const [showLogs, setShowLogs] = useState(false)
  const [pickedKey, setPickedKey] = useState<string | null>(null)
  const [briefs, setBriefs] = useState<Record<string, MoverBrief>>({})
  const [livePrices, setLivePrices] = useState<Record<string, number>>({})
  const [loadingSyms, setLoadingSyms] = useState<Record<string, boolean>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [batchProgress, setBatchProgress] = useState<{ done: number; total: number } | null>(null)
  const batchCancel = useRef(false)

  const radar = useQuery({
    queryKey: ["radar", 20],
    queryFn: ({ signal }) => on(signal).radar(20),
    // SSE pushes halts, news & completed AI briefs in <0.5s; keep a calm
    // backstop poll (6s while auto-briefing, 30s otherwise).
    refetchInterval: q => ((q.state.data?.auto_brief?.queued ?? 0) > 0 ? 6_000 : 30_000),
    refetchIntervalInBackground: true,
    staleTime: 3_000,
    retry: false,
  })

  const allRows = useMemo(() => radar.data?.rows ?? [], [radar.data])
  const watchSymsKey = useMemo(() => {
    const uniq = [...new Set(allRows.map(r => r.symbol).filter(Boolean))].slice(0, 60).sort()
    return uniq.join(",")
  }, [allRows])

  // Subscribe /radar to the tab's single live SSE stream: real-time row prices
  // plus instant push when new Nasdaq halts, news or AI briefs land.
  useEffect(() => {
    if (!live) return
    let t: number | null = null
    const bump = () => {
      if (t != null) return
      t = window.setTimeout(() => { t = null; void qc.invalidateQueries({ queryKey: ["radar", 20] }) }, 350)
    }
    const quotes = watchSymsKey ? watchSymsKey.split(",") : []
    const stop = watch({
      quotes,
      events: true,
      news: true,
      onQuotes: ticks => {
        setLivePrices(prev => {
          let changed = false
          const next = { ...prev }
          for (const tk of ticks) {
            if (!tk.stale && typeof tk.price === "number" && next[tk.symbol] !== tk.price) {
              next[tk.symbol] = tk.price
              changed = true
            }
          }
          return changed ? next : prev
        })
      },
      onHalts: bump,
      onBrief: bump,
      onNews: bump,
    })
    return () => { stop(); if (t != null) clearTimeout(t) }
  }, [live, watchSymsKey, qc])

  const briefFor = (row: RadarRow): MoverBrief | null => briefs[row.symbol] ?? row.brief ?? null

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return allRows.filter(r => {
      const b = briefs[r.symbol] ?? r.brief
      const dil = b?.dilution_flag ?? r.dilution_flag
      if (kind === "halt" && !r.halted) return false
      if (kind === "gainer" && r.kind !== "gainer") return false
      if (kind === "loser" && r.kind !== "loser") return false
      if (kind === "dilution" && !dil?.present) return false
      if (needle) {
        const blob = `${r.symbol} ${r.name ?? ""} ${r.latest_news?.title ?? ""} ${r.halt_reason ?? ""} ${b?.summary ?? ""}`.toLowerCase()
        if (!blob.includes(needle)) return false
      }
      return true
    })
  }, [allRows, kind, query, briefs])

  const dilutionCount = useMemo(
    () => allRows.filter(r => (briefs[r.symbol]?.dilution_flag ?? r.brief?.dilution_flag ?? r.dilution_flag)?.present).length,
    [allRows, briefs],
  )

  const rowKey = (r: RadarRow) => `${r.category}:${r.symbol}`
  const picked = useMemo(
    () => (pickedKey ? filtered.find(r => rowKey(r) === pickedKey) ?? allRows.find(r => rowKey(r) === pickedKey) ?? null : null),
    [pickedKey, filtered, allRows],
  )

  const runWhy = async (row: RadarRow) => {
    const sym = row.symbol
    setLoadingSyms(m => ({ ...m, [sym]: true }))
    setErrors(m => { const { [sym]: _drop, ...rest } = m; return rest })
    try {
      const res = await api.whyMoving(sym, {
        kind: row.halted ? "halt" : row.kind,
        change_pct: row.change_pct ?? null,
        halt_code: row.halt_code ?? null,
        halt_reason: row.halt_reason ?? null,
      })
      setBriefs(m => ({ ...m, [sym]: res }))
    } catch (e) {
      setErrors(m => ({ ...m, [sym]: String((e as Error)?.message ?? e) }))
    } finally {
      setLoadingSyms(m => ({ ...m, [sym]: false }))
    }
  }

  const briefTop10 = async () => {
    if (!aiOn || batchProgress) return
    const targets = filtered.filter(r => !briefFor(r)).slice(0, 10)
    if (!targets.length) return
    batchCancel.current = false
    setBatchProgress({ done: 0, total: targets.length })
    let done = 0
    // Bounded concurrency (2 at a time) so Cloud Run's 1 vCPU and 10-conn
    // Cloud SQL pool stay fast and never queue behind batch briefs.
    const queue = [...targets]
    const worker = async () => {
      while (queue.length && !batchCancel.current) {
        const row = queue.shift()
        if (!row) break
        await runWhy(row)
        done += 1
        setBatchProgress(cur => (cur ? { done, total: cur.total } : null))
      }
    }
    await Promise.all([worker(), worker()])
    setBatchProgress(null)
  }

  const openOnChart = (sym: string) => {
    add(sym)
    const next = symbols.includes(sym) ? symbols : [...symbols, sym]
    const board = new URLSearchParams({ symbols: next.join(","), symbol: sym })
    navigate(`/chart?${board}`)
  }

  const counts = radar.data?.counts ?? { total: 0, halts: 0, gainers: 0, losers: 0 }

  return (
    <>
      <div className="mb-2 flex items-center justify-between gap-2 px-4 pt-2 min-[901px]:pl-[44px]">
        <h1 className="text-emph font-bold tracking-tight">Radar</h1>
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
          title="Live catalyst radar"
          subtitle={radar.data
            ? `${filtered.length} stocks · halts, gainers & losers · updated ${newsTime(radar.data.updated_at)}${(radar.data.auto_brief?.queued ?? 0) > 0 ? ` · auto-briefing ${radar.data.auto_brief?.queued}` : ""}`
            : "watching stock halts, gainers and losers"}
          scroll="calc(100vh - 217px)"
          toolbarWraps
          toolbar={(
            <>
              <div className="inline-flex flex-wrap items-center gap-1">
                {([
                  ["all", `All · ${counts.total}`],
                  ["halt", `Halts · ${counts.halts}`],
                  ["gainer", `Gainers · ${counts.gainers}`],
                  ["loser", `Losers · ${counts.losers}`],
                  ...(dilutionCount > 0 ? [["dilution", `Dilution · ${dilutionCount}`] as [KindFilter, string]] : []),
                ] as [KindFilter, string][]).map(([id, label]) => (
                  <Btn key={id} variant="ghost" active={kind === id} onClick={() => setKind(id)}>
                    {label}
                  </Btn>
                ))}
              </div>
              <input
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder="Filter symbol or catalyst"
                aria-label="Filter radar rows"
                className={`${fieldCls} w-48`}
              />
              {aiOn && (
                batchProgress ? (
                  <Btn size="md" variant="danger" onClick={() => { batchCancel.current = true }}>
                    Stop ({batchProgress.done}/{batchProgress.total})
                  </Btn>
                ) : (
                  <Btn size="md" variant="strong" disabled={filtered.length === 0} onClick={() => void briefTop10()}
                       title="Run on-demand catalyst briefs for the top 10 visible rows that do not have one yet">
                    <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
                    Brief top 10
                  </Btn>
                )
              )}
              <Btn size="md" variant="ghost" disabled={radar.isFetching} onClick={() => void radar.refetch()}
                   className="ml-auto" title="Refresh movers and halts">
                <RefreshCw className={cn("h-[12px] w-[12px]", radar.isFetching && "animate-spin")} aria-hidden="true" />
                Refresh
              </Btn>
            </>
          )}
        >
          {radar.isPending && !radar.data ? (
            <Empty>Scanning movers and halts</Empty>
          ) : radar.isError ? (
            <QueryFailure error={radar.error}>the radar feed could not be loaded</QueryFailure>
          ) : filtered.length === 0 ? (
            <Empty>Nothing matches these filters right now.</Empty>
          ) : (
            <div className="divide-y divide-row-rule">
              {filtered.map(r => {
                const key = rowKey(r)
                const selected = pickedKey === key
                const b = briefFor(r)
                const busy = !!loadingSyms[r.symbol]
                const err = errors[r.symbol]
                const up = (r.change_pct ?? 0) >= 0
                return (
                  <div
                    key={key}
                    role="button"
                    tabIndex={0}
                    onClick={() => setPickedKey(selected ? null : key)}
                    onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setPickedKey(selected ? null : key) } }}
                    className={cn(
                      "flex flex-col gap-1.5 px-3 py-2.5 text-left transition-colors hover:bg-foreground/5 cursor-pointer",
                      selected && "bg-row-selected",
                      r.halted && "shadow-[inset_3px_0_0_var(--accent)]",
                    )}
                  >
                    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                      {r.halted && (
                        <span className="rounded-xs bg-accent px-1.5 text-label font-bold text-background"
                              title={r.halt_reason ?? "Trading halted"}>
                          HALT{r.halt_code ? ` · ${r.halt_code}` : ""}
                        </span>
                      )}
                      <span className="text-body font-bold tracking-ticker text-foreground">{r.symbol}</span>
                      {r.latest_filing && (
                        <a
                          href={r.latest_filing.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={e => e.stopPropagation()}
                          title={r.latest_filing.item_label ?? `SEC Form ${r.latest_filing.form}`}
                          className="shrink-0 rounded-xs border border-border bg-panel px-1.5 py-0.5 text-label font-semibold text-foreground hover:border-accent"
                        >
                          {r.latest_filing.form}{r.latest_filing.items.length ? ` · ${r.latest_filing.items.join(",")}` : ""} ↗
                        </a>
                      )}
                      {(() => {
                        const dil = b?.dilution_flag ?? r.dilution_flag
                        const tag = b?.catalyst_tag ?? r.catalyst_tag ?? (b ? (b.has_catalyst ? "catalyst" : "no_news") : null)
                        const cp = catalystPill(tag)
                        return (
                          <>
                            {dil?.present && (
                              dil.url ? (
                                <a
                                  href={dil.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  onClick={e => e.stopPropagation()}
                                  title={`Active offering / dilution filing (${dil.form || "SEC"}${dil.date ? ` · ${dil.date}` : ""})`}
                                  className="shrink-0 rounded-xs border border-loss/40 bg-loss/15 px-1.5 py-0.5 text-label font-semibold text-loss hover:underline"
                                >
                                  {dil.label} ↗
                                </a>
                              ) : (
                                <span
                                  title="Offering, convertible note, or share-supply dilution noted in filing/brief"
                                  className="shrink-0 rounded-xs border border-loss/40 bg-loss/15 px-1.5 py-0.5 text-label font-semibold text-loss"
                                >
                                  {dil.label}
                                </span>
                              )
                            )}
                            {cp && (
                              <span className={cn("shrink-0 rounded-xs border px-1.5 py-0.5 text-label font-semibold", cp.cls)}>
                                {cp.label}
                              </span>
                            )}
                          </>
                        )
                      })()}
                      <span className="min-w-0 flex-1 truncate text-caption text-muted-foreground">{r.name}</span>
                      {(livePrices[r.symbol] != null || r.price != null || r.change_pct != null) && (
                        <>
                          <span className="tnum text-body font-semibold text-foreground">{fmtPrice(livePrices[r.symbol] ?? r.price)}</span>
                          <span className={cn("tnum w-[72px] text-right text-body font-bold",
                            r.change_pct == null ? "text-muted-foreground" : up ? "text-gain" : "text-loss")}>
                            {fmtPct(r.change_pct)}
                          </span>
                          <span className="tnum hidden w-[66px] text-right text-caption text-muted-foreground sm:inline"
                                title="20-session average daily dollar volume">
                            {fmtMoney(r.liquidity)}
                          </span>
                        </>
                      )}
                      {aiOn && (
                        <Btn
                          size="sm"
                          variant={b ? "default" : "strong"}
                          disabled={busy}
                          onClick={e => { e.stopPropagation(); void runWhy(r) }}
                          title="Generate or refresh the plain-English catalyst brief"
                        >
                          <Sparkles className="h-[10px] w-[10px]" aria-hidden="true" />
                          {busy ? "Checking" : b ? "Refresh" : "Why?"}
                        </Btn>
                      )}
                    </div>

                    {/* HALT METADATA ON ITS OWN FULL-WIDTH LINE (2026-12-13, owner's
                        recording): placing halt_reason as a flex sibling beside the
                        AI brief squeezed the AI text into a narrow right-hand column
                        with a giant blank gap on the left. */}
                    {r.halted && (r.halt_reason || r.halt_time) && (
                      <div className="text-caption font-medium text-accent-700">
                        {r.halt_reason || "Trading halted"}
                        {r.halt_time ? <span className="ml-1.5 font-normal text-muted-foreground">· {fmtHaltTime(r.halt_time)}</span> : null}
                      </div>
                    )}

                    {/* Instant catalyst line: AI brief if present, else latest headline (full width) */}
                    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-body leading-[1.45]">
                      {b ? (
                        <span className="min-w-0 flex-1 text-foreground">
                          <span className="mr-1.5 text-label font-semibold text-accent-700">AI</span>
                          {b.summary}
                          {b.timing && (
                            <span className="mt-0.5 block text-caption text-muted-foreground">
                              <span className="font-medium text-foreground">Timing:</span> {b.timing}
                            </span>
                          )}
                          {b.why_direction && (
                            <span className="mt-0.5 block text-caption text-muted-foreground">
                              <span className="font-medium text-foreground">Why this moves it:</span> {b.why_direction}
                            </span>
                          )}
                        </span>
                      ) : r.latest_news ? (
                        <span className="min-w-0 flex-1 truncate text-caption text-muted-foreground">
                          <span className="mr-1.5 font-medium text-accent-700">{r.latest_news.source}</span>
                          <span className="mr-1.5">{newsTime(r.latest_news.published_at)}</span>
                          <span className="text-body text-foreground">{r.latest_news.title}</span>
                        </span>
                      ) : !r.halted && !r.latest_filing ? (
                        <span className="text-caption text-muted-foreground">No stored headline in last 72h</span>
                      ) : null}
                    </div>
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
                  <button type="button" aria-label="Close detail" onClick={() => setPickedKey(null)}
                          className="ml-1 text-muted-foreground hover:text-foreground">
                    <X className="h-[14px] w-[14px]" aria-hidden="true" />
                  </button>
                </div>
              )}
            >
              <div className="space-y-3 p-3">
                <div className="rounded-md border border-card-border bg-panel p-3.5 text-body">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <span className="text-body font-semibold text-foreground">Why {picked.symbol} is moving</span>
                    {aiOn && (
                      <Btn size="sm" variant="strong" disabled={busy} onClick={() => void runWhy(picked)}>
                        <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
                        {busy ? "Checking" : b ? "Refresh brief" : "Explain move"}
                      </Btn>
                    )}
                  </div>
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
                      {aiOn ? "Click Explain move to synthesize recent headlines, filings and live web news." : "Configure an AI key in server settings for on-demand catalyst briefs."}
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
    </>
  )
}
