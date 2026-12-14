import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Sparkles } from "lucide-react"
import { api, on, type CompanyBriefSource, type EarningsReactionBrief, type EarningsRow } from "@/lib/api"
import { useUserKeys } from "@/lib/queries"
import { Btn, Widget } from "@/components/terminal"

/** ON-DEMAND POST-EARNINGS REACTION & GUIDANCE CHECK (/earnings, 2026-12-13):
 * compares a newly filed SEC 8-K Exhibit 99.1 / 6-K against consensus, verifies
 * management's forward guidance direction (Raised / Cut / Maintained / Not given)
 * with a verbatim quote, and explains why the stock reacted that way. */

function verdictCls(v: string): string {
  if (v === "Beat" || v === "Raised") return "text-gain"
  if (v === "Missed" || v === "Cut") return "text-loss"
  return "text-foreground"
}

function SourceChips({ ids, byId }: { ids: string[]; byId: Map<string, CompanyBriefSource> }) {
  return (
    <>
      {ids.map(sid => {
        const src = byId.get(sid)
        if (!src) return null
        return src.url ? (
          <a
            key={sid}
            href={src.url}
            target="_blank"
            rel="noopener noreferrer"
            title={`${src.title}${src.at ? ` (${src.at})` : ""}`}
            className="ml-1 inline-block text-caption font-semibold text-accent-700 hover:underline"
          >
            [{src.label}]
          </a>
        ) : (
          <span
            key={sid}
            title={`${src.title}${src.at ? ` (${src.at})` : ""}`}
            className="ml-1 inline-block text-caption font-medium text-muted-foreground"
          >
            [{src.label}]
          </span>
        )
      })}
    </>
  )
}

export function EarningsReactionPanel({
  symbol,
  row,
  span = 12,
}: {
  symbol: string
  row?: EarningsRow | null
  span?: number
}) {
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const [fresh, setFresh] = useState<{ symbol: string; data: EarningsReactionBrief } | null>(null)
  const matchedRow = row && row.symbol.toUpperCase() === symbol.toUpperCase() ? row : null

  const cached = useQuery({
    queryKey: ["earnings-reaction-cached", symbol],
    queryFn: ({ signal }) => on(signal).earningsReactionCached(symbol),
    enabled: !!symbol && aiOn,
    staleTime: 60_000,
    retry: false,
  })

  const gen = useMutation({
    mutationFn: (force: boolean) => api.earningsReactionGenerate(symbol, {
      report_date: matchedRow?.report_date ?? null,
      move_pct: matchedRow?.move_pct ?? null,
      eps_estimate: matchedRow?.eps_estimate ?? null,
      revenue_estimate: matchedRow?.revenue_estimate ?? null,
      force,
    }),
    onSuccess: data => setFresh({ symbol, data }),
  })

  useEffect(() => {
    gen.reset()
    setFresh(cur => (cur?.symbol === symbol ? cur : null))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbol])

  const brief = (fresh?.symbol === symbol ? fresh.data : null) ?? cached.data?.brief ?? null
  const byId = useMemo(
    () => new Map((brief?.sources ?? []).map(s => [s.id, s])),
    [brief],
  )

  if (!aiOn || !symbol) return null

  return (
    <Widget
      span={span}
      symbol={symbol}
      title="Post-earnings reaction"
      subtitle={brief
        ? `AI release & guidance check${brief.report_date ? ` · ${brief.report_date}` : ""}${brief.cached ? " · cached" : ""} · no investment advice`
        : "beat/miss vs consensus, verbatim guidance direction and why the stock moved"}
      actions={(
        <Btn
          size="sm"
          variant={brief ? "default" : "strong"}
          disabled={gen.isPending}
          onClick={() => gen.mutate(Boolean(brief))}
        >
          <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
          {gen.isPending ? "Reading release" : brief ? "Refresh check" : "Reaction & guidance"}
        </Btn>
      )}
    >
      <div className="p-3.5 text-emph">
        {gen.isError && (
          <p className="mb-2 text-body text-loss">
            Could not analyze release — {String((gen.error as Error)?.message ?? gen.error)}
          </p>
        )}
        {!brief ? (
          <p className="text-body text-muted-foreground">
            Click <span className="font-semibold text-foreground">Reaction &amp; guidance</span> to read {symbol}&apos;s latest SEC earnings release (Exhibit 99.1), compare headline figures to expectations, verify whether forward guidance was raised or cut, and explain the price reaction.
          </p>
        ) : (
          <div className="space-y-3.5">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
                <div className="text-caption uppercase tracking-caps text-muted-foreground">EPS vs Est</div>
                <div className={`mt-0.5 text-figure font-semibold ${verdictCls(brief.results_vs_expectations.eps_verdict)}`}>
                  {brief.results_vs_expectations.eps_verdict}
                </div>
              </div>
              <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
                <div className="text-caption uppercase tracking-caps text-muted-foreground">Rev vs Est</div>
                <div className={`mt-0.5 text-figure font-semibold ${verdictCls(brief.results_vs_expectations.revenue_verdict)}`}>
                  {brief.results_vs_expectations.revenue_verdict}
                </div>
              </div>
              <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
                <div className="text-caption uppercase tracking-caps text-muted-foreground">Guidance</div>
                <div className={`mt-0.5 text-figure font-semibold ${verdictCls(brief.guidance.direction)}`}>
                  {brief.guidance.direction}
                </div>
              </div>
              <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
                <div className="text-caption uppercase tracking-caps text-muted-foreground">Move</div>
                <div className={`tnum mt-0.5 text-figure font-semibold ${
                  brief.move_pct == null ? "text-muted-foreground"
                    : brief.move_pct >= 0 ? "text-gain" : "text-loss"
                }`}>
                  {brief.move_pct == null ? "—" : `${brief.move_pct >= 0 ? "+" : ""}${brief.move_pct.toFixed(2)}%`}
                </div>
              </div>
            </div>

            {brief.headline && (
              <p className="text-figure font-semibold text-foreground">{brief.headline}</p>
            )}
            <p className="leading-[1.55] text-foreground">{brief.summary}</p>

            {brief.why_moved && (
              <p className="rounded border border-row-rule bg-panel/40 px-3 py-2 text-emph leading-[1.5] text-foreground">
                <span className="font-semibold text-muted-foreground">Why it moved: </span>
                {brief.why_moved}
              </p>
            )}

            {(brief.guidance.summary || brief.guidance.quote) && (
              <div className="border-t border-row-rule pt-3">
                <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-caption font-semibold uppercase tracking-caps text-muted-foreground">
                    Forward guidance ({brief.guidance.direction})
                  </h3>
                  {brief.guidance.filing_url && (
                    <a
                      href={brief.guidance.filing_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-caption font-semibold text-accent-700 hover:underline"
                    >
                      {brief.guidance.filing_label || "Open SEC filing"}
                    </a>
                  )}
                </div>
                {brief.guidance.summary && (
                  <p className="leading-[1.5] text-foreground">{brief.guidance.summary}</p>
                )}
                {brief.guidance.quote && (
                  <p className="mt-1.5 rounded border border-row-rule bg-panel/60 px-2.5 py-1.5 text-body italic text-muted-foreground">
                    &ldquo;{brief.guidance.quote}&rdquo;
                    <span className="ml-1.5 not-italic text-caption text-gain">verified verbatim</span>
                  </p>
                )}
              </div>
            )}

            {brief.drivers.length > 0 && (
              <div className="border-t border-row-rule pt-3">
                <h3 className="mb-1.5 text-caption font-semibold uppercase tracking-caps text-muted-foreground">
                  Reaction drivers
                </h3>
                <ul className="space-y-1.5">
                  {brief.drivers.map((d, i) => (
                    <li key={i} className="leading-[1.5] text-foreground">
                      <span className="font-semibold">{d.topic}:</span> {d.detail}
                      <SourceChips ids={d.source_ids} byId={byId} />
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
    </Widget>
  )
}
