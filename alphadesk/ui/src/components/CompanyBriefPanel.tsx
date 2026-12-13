import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Sparkles } from "lucide-react"
import { api, on, type CompanyBrief, type CompanyBriefSource } from "@/lib/api"
import { useUserKeys } from "@/lib/queries"
import { Btn, Widget } from "@/components/terminal"

/** ON-DEMAND COMPANY BRIEF (2026-12-13, the owner): what changed recently plus
 * balanced Bull drivers and Bear drivers grounded strictly in quote, SEC XBRL,
 * SEC filings, Form 4 insider trades, analyst data and recent news.
 *
 * Loads any already-cached brief automatically (zero AI calls on mount);
 * generating or refreshing requires an explicit click. Every bullet cites real
 * clickable source chips. */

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
            className="ml-1 inline-block text-label font-semibold text-accent-700 hover:underline"
          >
            [{src.label}]
          </a>
        ) : (
          <span
            key={sid}
            title={`${src.title}${src.at ? ` (${src.at})` : ""}`}
            className="ml-1 inline-block text-label font-medium text-muted-foreground"
          >
            [{src.label}]
          </span>
        )
      })}
    </>
  )
}

export function CompanyBriefPanel({ symbol, span = 12 }: { symbol: string; span?: number }) {
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const [fresh, setFresh] = useState<{ symbol: string; data: CompanyBrief } | null>(null)

  const cached = useQuery({
    queryKey: ["company-brief-cached", symbol],
    queryFn: ({ signal }) => on(signal).companyBriefCached(symbol),
    enabled: !!symbol && aiOn,
    staleTime: 60_000,
    retry: false,
  })

  const gen = useMutation({
    mutationFn: (force: boolean) => api.companyBriefGenerate(symbol, force),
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

  return (
    <Widget
      span={span}
      symbol={symbol}
      title="Company brief"
      subtitle={brief
        ? `AI synthesis · ${brief.source_counts.news} news · ${brief.source_counts.filings} filings · ${brief.source_counts.insiders} Form 4s · no investment advice`
        : "what changed, bull drivers and bear drivers — grounded in your filings, news and stats"}
      actions={(
        <Btn
          size="sm"
          variant={brief ? "default" : "strong"}
          disabled={gen.isPending}
          onClick={() => gen.mutate(Boolean(brief))}
        >
          <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
          {gen.isPending ? "Building brief" : brief ? "Refresh brief" : "Generate brief"}
        </Btn>
      )}
    >
      <div className="p-3.5 text-body">
        {gen.isError && (
          <p className="mb-2 text-caption text-loss">
            Could not generate brief — {String((gen.error as Error)?.message ?? gen.error)}
          </p>
        )}
        {!brief ? (
          <p className="text-caption text-muted-foreground">
            Click <span className="font-semibold text-foreground">Generate brief</span> to synthesize {symbol}&apos;s latest SEC filed financials, recent filings, Form 4 insider trades, analyst revisions and headlines into what changed, bull drivers and bear drivers.
          </p>
        ) : (
          <div className="space-y-3.5">
            <p className="leading-[1.55] text-foreground">{brief.overview}</p>

            {brief.what_changed.length > 0 && (
              <div className="border-t border-row-rule pt-3">
                <h3 className="mb-1.5 text-label font-semibold uppercase tracking-caps text-muted-foreground">
                  What changed recently
                </h3>
                <ul className="list-disc space-y-1.5 pl-4 text-body leading-[1.5] text-foreground">
                  {brief.what_changed.map((b, i) => (
                    <li key={i}>
                      <span>{b.text}</span>
                      <SourceChips ids={b.source_ids} byId={byId} />
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {(brief.bull_drivers.length > 0 || brief.bear_drivers.length > 0) && (
              <div className="grid grid-cols-1 gap-3 border-t border-row-rule pt-3 md:grid-cols-2">
                <div className="rounded-md border border-gain/25 bg-gain/[0.04] p-3">
                  <h3 className="mb-1.5 text-label font-semibold uppercase tracking-caps text-gain">
                    Bull drivers
                  </h3>
                  {brief.bull_drivers.length > 0 ? (
                    <ul className="list-disc space-y-1.5 pl-4 text-caption leading-[1.5] text-foreground">
                      {brief.bull_drivers.map((b, i) => (
                        <li key={i}>
                          <span>{b.text}</span>
                          <SourceChips ids={b.source_ids} byId={byId} />
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-caption text-muted-foreground">None highlighted in the available sources.</p>
                  )}
                </div>
                <div className="rounded-md border border-loss/25 bg-loss/[0.04] p-3">
                  <h3 className="mb-1.5 text-label font-semibold uppercase tracking-caps text-loss">
                    Bear drivers &amp; risks
                  </h3>
                  {brief.bear_drivers.length > 0 ? (
                    <ul className="list-disc space-y-1.5 pl-4 text-caption leading-[1.5] text-foreground">
                      {brief.bear_drivers.map((b, i) => (
                        <li key={i}>
                          <span>{b.text}</span>
                          <SourceChips ids={b.source_ids} byId={byId} />
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-caption text-muted-foreground">None highlighted in the available sources.</p>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </Widget>
  )
}
