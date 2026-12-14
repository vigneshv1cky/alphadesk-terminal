import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Sparkles } from "lucide-react"
import { api, on, type BoardBrief, type CompanyBriefSource } from "@/lib/api"
import { useUserKeys } from "@/lib/queries"
import { Btn, Widget } from "@/components/terminal"

/** ON-DEMAND BOARD BRIEF (/portfolio, 2026-12-13): scans every ticker on the
 * reader's board in exact board order (never ranked or scored) and summarizes
 * today's moves, 48h news, recent SEC filings and Form 4 insider trades. */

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

export function BoardBriefPanel({
  symbols,
  onPick,
  span = 12,
}: {
  symbols: string[]
  onPick?: (symbol: string) => void
  span?: number
}) {
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const keyStr = symbols.join(",")
  const [fresh, setFresh] = useState<{ key: string; data: BoardBrief } | null>(null)

  const cached = useQuery({
    queryKey: ["board-brief-cached", keyStr],
    queryFn: ({ signal }) => on(signal).boardBriefCached(symbols),
    enabled: symbols.length > 0 && aiOn,
    staleTime: 60_000,
    retry: false,
  })

  const gen = useMutation({
    mutationFn: (force: boolean) => api.boardBriefGenerate(symbols, force),
    onSuccess: data => setFresh({ key: keyStr, data }),
  })

  useEffect(() => {
    gen.reset()
    setFresh(cur => (cur?.key === keyStr ? cur : null))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [keyStr])

  const brief = (fresh?.key === keyStr ? fresh.data : null) ?? cached.data?.brief ?? null
  const byId = useMemo(
    () => new Map((brief?.sources ?? []).map(s => [s.id, s])),
    [brief],
  )

  if (!aiOn || !symbols.length) return null

  return (
    <Widget
      span={span}
      title="Board brief"
      subtitle={brief
        ? `AI session digest · ${brief.source_counts.symbols} symbols · ${brief.source_counts.news} news · ${brief.source_counts.filings} filings${brief.cached ? " · cached" : ""} · no investment advice`
        : `what changed across your ${symbols.length} board ${symbols.length === 1 ? "symbol" : "symbols"} — quotes, 48h news, SEC filings and insiders`}
      actions={(
        <Btn
          size="sm"
          variant={brief ? "default" : "strong"}
          disabled={gen.isPending}
          onClick={() => gen.mutate(Boolean(brief))}
        >
          <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
          {gen.isPending ? "Briefing board" : brief ? "Refresh brief" : "Brief my board"}
        </Btn>
      )}
    >
      <div className="p-3.5 text-body">
        {gen.isError && (
          <p className="mb-2 text-caption text-loss">
            Could not build board brief — {String((gen.error as Error)?.message ?? gen.error)}
          </p>
        )}
        {!brief ? (
          <p className="text-caption text-muted-foreground">
            Click <span className="font-semibold text-foreground">Brief my board</span> to scan every chip on your board ({symbols.slice(0, 8).join(", ")}{symbols.length > 8 ? ` +${symbols.length - 8} more` : ""}) for price moves, recent news, new SEC filings and Form 4 insider trades in board order.
          </p>
        ) : (
          <div className="space-y-3">
            {brief.headline && (
              <p className="text-emph font-semibold text-foreground">{brief.headline}</p>
            )}
            <p className="leading-[1.55] text-foreground">{brief.overview}</p>

            <div className="grid grid-cols-1 gap-2 border-t border-row-rule pt-3 md:grid-cols-2">
              {brief.by_symbol.map(item => {
                const up = (item.change_pct ?? 0) >= 0
                return (
                  <div
                    key={item.symbol}
                    onClick={() => onPick?.(item.symbol)}
                    className={`rounded border border-row-rule bg-panel/40 px-3 py-2 ${onPick ? "cursor-pointer hover:bg-panel/70" : ""}`}
                  >
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="num font-semibold tracking-ticker text-foreground">{item.symbol}</span>
                        <span className="rounded bg-foreground/10 px-1.5 py-0.5 text-label text-muted-foreground">
                          {item.status}
                        </span>
                      </div>
                      <div className="tnum text-caption">
                        {item.price != null ? `$${item.price.toFixed(2)}` : ""}
                        {item.change_pct != null && (
                          <span className={`ml-1.5 font-semibold ${up ? "text-gain" : "text-loss"}`}>
                            {up ? "+" : ""}{item.change_pct.toFixed(2)}%
                          </span>
                        )}
                      </div>
                    </div>
                    <p className="text-caption leading-[1.45] text-muted-foreground">
                      {item.detail}
                      <SourceChips ids={item.source_ids} byId={byId} />
                    </p>
                  </div>
                )
              })}
            </div>
          </div>
        )}
      </div>
    </Widget>
  )
}
