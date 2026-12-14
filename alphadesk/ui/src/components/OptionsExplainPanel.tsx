import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Sparkles } from "lucide-react"
import { api, on, type CompanyBriefSource, type OptionsExplain } from "@/lib/api"
import { useUserKeys } from "@/lib/queries"
import { Btn, Widget } from "@/components/terminal"

/** ON-DEMAND OPTIONS POSITIONING EXPLAINER (/options, 2026-12-13): displays
 * deterministic chain & flow statistics (implied move, put/call ratio, largest
 * call & put OI walls, ATM IV vs 20d realized vol) alongside a plain-English
 * explanation of what the options market is pricing. */

const compact = (n: number | null | undefined) => {
  if (n == null) return "—"
  if (n >= 1e6) return `${(n / 1e6).toFixed(2)}M`
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)}K`
  return `${n}`
}

function SourceChips({ ids, byId }: { ids: string[]; byId: Map<string, CompanyBriefSource> }) {
  return (
    <>
      {ids.map(sid => {
        const src = byId.get(sid)
        if (!src) return null
        return (
          <span
            key={sid}
            title={src.title}
            className="ml-1 inline-block text-caption font-medium text-muted-foreground"
          >
            [{src.label}]
          </span>
        )
      })}
    </>
  )
}

export function OptionsExplainPanel({
  symbol,
  expiry,
  span = 12,
}: {
  symbol: string
  expiry?: string | null
  span?: number
}) {
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const keyStr = `${symbol}:${expiry ?? ""}`
  const [fresh, setFresh] = useState<{ key: string; data: OptionsExplain } | null>(null)

  const cached = useQuery({
    queryKey: ["options-explain-cached", symbol, expiry ?? ""],
    queryFn: ({ signal }) => on(signal).optionsExplainCached(symbol, expiry),
    enabled: !!symbol && aiOn,
    staleTime: 60_000,
    retry: false,
  })

  const gen = useMutation({
    mutationFn: (force: boolean) => api.optionsExplainGenerate(symbol, expiry, force),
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

  if (!aiOn || !symbol) return null

  const st = brief?.stats
  const im = st?.implied_move

  return (
    <Widget
      span={span}
      symbol={symbol}
      title="Options positioning"
      subtitle={brief
        ? `AI chain & flow read · exp ${brief.expiry}${brief.cached ? " · cached" : ""} · no trade advice`
        : "implied move, put/call tilt, open-interest walls and IV vs realized volatility"}
      actions={(
        <Btn
          size="sm"
          variant={brief ? "default" : "strong"}
          disabled={gen.isPending}
          onClick={() => gen.mutate(Boolean(brief))}
        >
          <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
          {gen.isPending ? "Reading chain" : brief ? "Refresh read" : "Explain positioning"}
        </Btn>
      )}
    >
      <div className="p-3.5 text-emph">
        {gen.isError && (
          <p className="mb-2 text-body text-loss">
            Could not explain options positioning — {String((gen.error as Error)?.message ?? gen.error)}
          </p>
        )}
        {!brief ? (
          <p className="text-body text-muted-foreground">
            Click <span className="font-semibold text-foreground">Explain positioning</span> to compute {symbol}&apos;s ATM straddle implied move, put/call ratios, largest call and put open-interest walls, ATM implied vs. 20-day realized volatility, and explain what this expiration is pricing.
          </p>
        ) : (
          <div className="space-y-3.5">
            {st && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
                  <div className="text-caption uppercase tracking-caps text-muted-foreground">Implied move</div>
                  <div className="tnum mt-0.5 text-figure font-semibold text-foreground">
                    {im ? `±${im.implied_move_pct.toFixed(1)}%` : "—"}
                  </div>
                  <div className="text-caption text-muted-foreground">
                    {im ? `$${im.low_price.toFixed(2)}–$${im.high_price.toFixed(2)}` : st.expiry}
                  </div>
                </div>
                <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
                  <div className="text-caption uppercase tracking-caps text-muted-foreground">Put / Call Vol</div>
                  <div className="tnum mt-0.5 text-figure font-semibold text-foreground">
                    {st.pc_volume_ratio != null ? st.pc_volume_ratio.toFixed(2) : "—"}
                  </div>
                  <div className="tnum text-caption text-muted-foreground">
                    P {compact(st.put_volume)} · C {compact(st.call_volume)}
                  </div>
                </div>
                <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
                  <div className="text-caption uppercase tracking-caps text-muted-foreground">Call OI wall</div>
                  <div className="tnum mt-0.5 text-figure font-semibold text-gain">
                    {st.call_wall ? `$${st.call_wall.strike.toFixed(0)}` : "—"}
                  </div>
                  <div className="tnum text-caption text-muted-foreground">
                    {st.call_wall ? `${compact(st.call_wall.oi)} OI` : "no OI"}
                  </div>
                </div>
                <div className="rounded border border-row-rule bg-panel/50 px-2.5 py-2">
                  <div className="text-caption uppercase tracking-caps text-muted-foreground">Put OI wall</div>
                  <div className="tnum mt-0.5 text-figure font-semibold text-loss">
                    {st.put_wall ? `$${st.put_wall.strike.toFixed(0)}` : "—"}
                  </div>
                  <div className="tnum text-caption text-muted-foreground">
                    {st.put_wall ? `${compact(st.put_wall.oi)} OI` : "no OI"}
                  </div>
                </div>
              </div>
            )}

            <p className="leading-[1.55] text-foreground">{brief.summary}</p>

            {brief.bullets.length > 0 && (
              <ul className="space-y-1.5 border-t border-row-rule pt-3">
                {brief.bullets.map((b, i) => (
                  <li key={i} className="leading-[1.5] text-foreground">
                    <span className="font-semibold">{b.topic}:</span> {b.detail}
                    <SourceChips ids={b.source_ids} byId={byId} />
                  </li>
                ))}
              </ul>
            )}

            {brief.caveat && (
              <p className="border-t border-row-rule pt-2 text-body text-muted-foreground">
                {brief.caveat}
              </p>
            )}
          </div>
        )}
      </div>
    </Widget>
  )
}
