import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Sparkles } from "lucide-react"
import { api, on, type CompanyBriefSource, type EarningsPreBrief, type EarningsRow } from "@/lib/api"
import { useUserKeys } from "@/lib/queries"
import { Btn, Widget } from "@/components/terminal"

/** ON-DEMAND PRE-EARNINGS BRIEF (2026-12-13, the owner): "what to watch before
 * earnings" combining Wall Street consensus EPS/revenue, options-implied +/-%
 * move from the nearest post-earnings ATM straddle, management's verbatim
 * prior-quarter guidance from last quarter's SEC Exhibit 99.1, and 3-4 concrete
 * watchpoints. Loads cached briefs automatically (zero AI calls on mount);
 * generating or refreshing requires an explicit click. */

function fmtRev(v: number | null | undefined): string {
  if (v == null) return "—"
  const sign = v < 0 ? "-" : ""
  const a = Math.abs(v)
  if (a >= 1e12) return `${sign}$${(a / 1e12).toFixed(2)}T`
  if (a >= 1e9) return `${sign}$${(a / 1e9).toFixed(2)}B`
  if (a >= 1e6) return `${sign}$${(a / 1e6).toFixed(2)}M`
  return `${sign}$${a.toFixed(0)}`
}

function fmtEps(v: number | null | undefined): string {
  if (v == null) return "—"
  return v < 0 ? `-$${Math.abs(v).toFixed(2)}` : `$${v.toFixed(2)}`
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

export function EarningsPreBriefPanel({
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
  const [fresh, setFresh] = useState<{ symbol: string; data: EarningsPreBrief } | null>(null)
  const matchedRow = row && row.symbol.toUpperCase() === symbol.toUpperCase() ? row : null

  const cached = useQuery({
    queryKey: ["earnings-prebrief-cached", symbol],
    queryFn: ({ signal }) => on(signal).earningsPreBriefCached(symbol),
    enabled: !!symbol && aiOn,
    staleTime: 60_000,
    retry: false,
  })

  const gen = useMutation({
    mutationFn: (force: boolean) => api.earningsPreBriefGenerate(symbol, {
      report_date: matchedRow?.report_date ?? null,
      session: matchedRow?.session ?? null,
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

  if (!aiOn) return null

  const estEps = brief?.consensus?.eps ?? matchedRow?.eps_estimate ?? null
  const estRev = brief?.consensus?.revenue ?? matchedRow?.revenue_estimate ?? null
  const implied = brief?.implied_move ?? null

  return (
    <Widget
      span={span}
      symbol={symbol}
      title="Pre-earnings brief"
      subtitle={brief
        ? `AI expectations check${brief.report_date ? ` · ${brief.report_date}` : ""}${brief.session ? ` ${brief.session}` : ""}${brief.cached ? " · cached" : ""} · no investment advice`
        : "consensus bar, options-implied swing, prior-quarter guidance and watchpoints"}
      actions={(
        <Btn
          size="sm"
          variant={brief ? "default" : "strong"}
          disabled={gen.isPending}
          onClick={() => gen.mutate(Boolean(brief))}
        >
          <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
          {gen.isPending ? "Building brief" : brief ? "Refresh brief" : "Pre-earnings brief"}
        </Btn>
      )}
    >
      <div className="p-3.5 text-emph">
        {gen.isError && (
          <p className="mb-2 text-body text-loss">
            Could not build pre-earnings brief — {String((gen.error as Error)?.message ?? gen.error)}
          </p>
        )}

        {(estEps != null || estRev != null || implied != null) && (
          <div className="mb-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
            <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
              <div className="text-caption uppercase tracking-caps text-muted-foreground">Consensus EPS</div>
              <div className="tnum mt-0.5 text-figure font-semibold text-foreground">{fmtEps(estEps)}</div>
              {brief?.consensus?.analysts ? (
                <div className="text-caption text-muted-foreground">{brief.consensus.analysts} analysts</div>
              ) : null}
            </div>
            <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
              <div className="text-caption uppercase tracking-caps text-muted-foreground">Consensus Rev</div>
              <div className="tnum mt-0.5 text-figure font-semibold text-foreground">{fmtRev(estRev)}</div>
              <div className="text-caption text-muted-foreground">Wall Street forecast</div>
            </div>
            <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
              <div className="text-caption uppercase tracking-caps text-muted-foreground">Options implied</div>
              <div className="tnum mt-0.5 text-figure font-semibold text-foreground">
                {implied ? `±${implied.implied_move_pct.toFixed(1)}%` : "—"}
              </div>
              <div className="text-caption text-muted-foreground">
                {implied
                  ? `$${implied.low_price.toFixed(2)}–$${implied.high_price.toFixed(2)} by ${implied.expiry}`
                  : "Run brief to price ATM straddle"}
              </div>
            </div>
          </div>
        )}

        {!brief ? (
          <p className="text-body text-muted-foreground">
            Click <span className="font-semibold text-foreground">Pre-earnings brief</span> to pull {symbol}&apos;s consensus expectations, options-implied move, management&apos;s verbatim prior-quarter guidance from SEC filings, and the key watchpoints for this release.
          </p>
        ) : (
          <div className="space-y-3.5">
            <p className="leading-[1.55] text-foreground">{brief.setup_summary}</p>

            {brief.prior_guidance && (brief.prior_guidance.summary || brief.prior_guidance.quote) && (
              <div className="border-t border-row-rule pt-3">
                <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-caption font-semibold uppercase tracking-caps text-muted-foreground">
                    Prior-quarter management guidance
                  </h3>
                  {brief.prior_guidance.filing_url && (
                    <a
                      href={brief.prior_guidance.filing_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-caption font-semibold text-accent-700 hover:underline"
                    >
                      {brief.prior_guidance.filing_label || "Open SEC filing"}
                    </a>
                  )}
                </div>
                {brief.prior_guidance.summary && (
                  <p className="text-emph leading-[1.5] text-foreground">{brief.prior_guidance.summary}</p>
                )}
                {brief.prior_guidance.quote && (
                  <p className="mt-1.5 rounded border border-row-rule bg-panel/60 px-2.5 py-1.5 text-body italic text-muted-foreground">
                    &ldquo;{brief.prior_guidance.quote}&rdquo;
                    <span className="ml-1.5 not-italic text-caption text-gain">verified verbatim</span>
                  </p>
                )}
              </div>
            )}

            {brief.watchpoints.length > 0 && (
              <div className="border-t border-row-rule pt-3">
                <h3 className="mb-1.5 text-caption font-semibold uppercase tracking-caps text-muted-foreground">
                  What to watch
                </h3>
                <ul className="space-y-1.5">
                  {brief.watchpoints.map((w, i) => (
                    <li key={i} className="leading-[1.5] text-foreground">
                      <span className="font-semibold">{w.topic}:</span> {w.detail}
                      <SourceChips ids={w.source_ids} byId={byId} />
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {brief.risks.length > 0 && (
              <div className="border-t border-row-rule pt-3">
                <h3 className="mb-1.5 text-caption font-semibold uppercase tracking-caps text-muted-foreground">
                  Surprise triggers
                </h3>
                <ul className="space-y-1">
                  {brief.risks.map((r, i) => (
                    <li key={i} className="leading-[1.5] text-muted-foreground">
                      {r.text}
                      <SourceChips ids={r.source_ids} byId={byId} />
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
