import { useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Sparkles } from "lucide-react"
import { api, on, type MarketPulse } from "@/lib/api"
import { useBoardSymbols } from "@/lib/boardSymbols"
import { useUserKeys } from "@/lib/queries"
import { newsTime } from "@/lib/newsClock"
import { Btn, Widget } from "@/components/terminal"

/** ON-DEMAND MARKET PULSE (2026-12-13, the owner): summarizes today's leading
 * and lagging sectors, Treasury yields and macro headlines in plain English on
 * the Sectors page. Loads any cached brief with zero AI calls; generates or
 * refreshes on click (fast tier: GPT-6 Luna). */
export function MarketPulsePanel({ span = 12 }: { span?: number }) {
  const { data: userKeys } = useUserKeys()
  const { add } = useBoardSymbols()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const [fresh, setFresh] = useState<MarketPulse | null>(null)

  const cached = useQuery({
    queryKey: ["market-pulse-cached"],
    queryFn: ({ signal }) => on(signal).marketPulseCached(),
    enabled: aiOn,
    staleTime: 60_000,
    retry: false,
  })

  const gen = useMutation({
    mutationFn: (force: boolean) => api.marketPulseGenerate(force),
    onSuccess: data => setFresh(data),
  })

  const pulse = fresh ?? cached.data?.pulse ?? null
  const byId = useMemo(
    () => new Map((pulse?.sources ?? []).map(s => [s.id, s])),
    [pulse],
  )

  if (!aiOn) return null

  return (
    <Widget
      span={span}
      title="Market pulse"
      subtitle={pulse
        ? `AI macro brief · updated ${newsTime(pulse.updated_at)} · no investment advice`
        : "today's sector rotation, Treasury yields and macro headlines in plain English"}
      actions={(
        <Btn
          size="sm"
          variant={pulse ? "default" : "strong"}
          disabled={gen.isPending}
          onClick={() => gen.mutate(Boolean(pulse))}
        >
          <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
          {gen.isPending ? "Reading tape" : pulse ? "Refresh pulse" : "Generate pulse"}
        </Btn>
      )}
    >
      <div className="p-3.5 text-emph">
        {gen.isError && (
          <p className="mb-2 text-body text-loss">
            Could not generate market pulse — {String((gen.error as Error)?.message ?? gen.error)}
          </p>
        )}
        {!pulse ? (
          <p className="text-body text-muted-foreground">
            Click <span className="font-semibold text-foreground">Generate pulse</span> to summarize today&apos;s leading and lagging sectors, Treasury yield moves and top macro headlines.
          </p>
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <p className="text-figure font-bold tracking-tight text-foreground">{pulse.headline}</p>
              {(pulse.leading_sectors.length > 0 || pulse.lagging_sectors.length > 0) && (
                <div className="flex flex-wrap items-center gap-1.5 text-caption">
                  {pulse.leading_sectors.slice(0, 2).map(s => (
                    <button key={s.symbol} type="button" onClick={() => add(s.symbol)}
                            className="tnum rounded-xs border border-gain/30 bg-gain/10 px-1.5 py-0.5 font-semibold text-gain hover:border-gain">
                      {s.symbol} {s.change_pct >= 0 ? "+" : ""}{s.change_pct.toFixed(2)}%
                    </button>
                  ))}
                  {pulse.lagging_sectors.slice(0, 2).map(s => (
                    <button key={s.symbol} type="button" onClick={() => add(s.symbol)}
                            className="tnum rounded-xs border border-loss/30 bg-loss/10 px-1.5 py-0.5 font-semibold text-loss hover:border-loss">
                      {s.symbol} {s.change_pct >= 0 ? "+" : ""}{s.change_pct.toFixed(2)}%
                    </button>
                  ))}
                </div>
              )}
            </div>
            <p className="leading-[1.55] text-foreground">{pulse.overview}</p>
            {pulse.bullets.length > 0 && (
              <ul className="list-disc space-y-1.5 border-t border-row-rule pt-2.5 pl-4 text-emph leading-[1.5] text-foreground">
                {pulse.bullets.map((b, i) => (
                  <li key={i}>
                    <span>{b.text}</span>
                    {b.source_ids.map(sid => {
                      const src = byId.get(sid)
                      if (!src) return null
                      return src.url ? (
                        <a key={sid} href={src.url} target="_blank" rel="noopener noreferrer"
                           title={`${src.title}${src.at ? ` (${src.at})` : ""}`}
                           className="ml-1 inline-block text-caption font-semibold text-accent-700 hover:underline">
                          [{src.label}]
                        </a>
                      ) : (
                        <span key={sid} title={src.title}
                              className="ml-1 inline-block text-caption font-medium text-muted-foreground">
                          [{src.label}]
                        </span>
                      )
                    })}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </Widget>
  )
}
