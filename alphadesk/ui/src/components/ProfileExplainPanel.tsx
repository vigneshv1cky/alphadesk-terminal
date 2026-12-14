import { useEffect, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Sparkles } from "lucide-react"
import { api, on, type ProfilePlainEnglish } from "@/lib/api"
import { useUserKeys } from "@/lib/queries"
import { Btn, Widget } from "@/components/terminal"

/** ON-DEMAND BUSINESS IN PLAIN ENGLISH (/profile, 2026-12-13): turns a
 * company's latest SEC Form 10-K / 20-F into a concise 1-minute tear sheet
 * (how it makes money, segments, structural risks, verbatim quote), cached
 * permanently per annual-report accession. */

export function ProfileExplainPanel({ symbol, span = 12 }: { symbol: string; span?: number }) {
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const [fresh, setFresh] = useState<{ symbol: string; data: ProfilePlainEnglish } | null>(null)

  const cached = useQuery({
    queryKey: ["profile-plain-cached", symbol],
    queryFn: ({ signal }) => on(signal).profilePlainEnglishCached(symbol),
    enabled: !!symbol && aiOn,
    staleTime: 300_000,
    retry: false,
  })

  const gen = useMutation({
    mutationFn: (force: boolean) => api.profilePlainEnglishGenerate(symbol, force),
    onSuccess: data => setFresh({ symbol, data }),
  })

  useEffect(() => {
    gen.reset()
    setFresh(cur => (cur?.symbol === symbol ? cur : null))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbol])

  const brief = (fresh?.symbol === symbol ? fresh.data : null) ?? cached.data?.brief ?? null

  if (!aiOn || !symbol) return null

  return (
    <Widget
      span={span}
      symbol={symbol}
      title="Business in plain English"
      subtitle={brief
        ? `AI 10-K summary · ${brief.filing_label}${brief.cached ? " · cached" : ""} · no investment advice`
        : "how the company makes money, revenue segments and structural risks from its SEC annual report"}
      actions={(
        <Btn
          size="sm"
          variant={brief ? "default" : "strong"}
          disabled={gen.isPending}
          onClick={() => gen.mutate(Boolean(brief))}
        >
          <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
          {gen.isPending ? "Reading 10-K" : brief ? "Refresh summary" : "Plain English"}
        </Btn>
      )}
    >
      <div className="p-3.5 text-emph">
        {gen.isError && (
          <p className="mb-2 text-body text-loss">
            Could not summarize business — {String((gen.error as Error)?.message ?? gen.error)}
          </p>
        )}
        {!brief ? (
          <p className="text-body text-muted-foreground">
            Click <span className="font-semibold text-foreground">Plain English</span> to turn {symbol}&apos;s latest SEC annual report into a jargon-free breakdown of how it makes money, its core segments and structural risks (cached per annual report).
          </p>
        ) : (
          <div className="space-y-3.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <p className="text-figure font-semibold text-foreground">{brief.one_liner}</p>
              {brief.filing_url && (
                <a
                  href={brief.filing_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-caption font-semibold text-accent-700 hover:underline"
                >
                  Open {brief.filing_label}
                </a>
              )}
            </div>

            {brief.how_it_makes_money && (
              <p className="leading-[1.55] text-foreground">{brief.how_it_makes_money}</p>
            )}

            {brief.quote && (
              <p className="rounded border border-row-rule bg-panel/60 px-2.5 py-1.5 text-body italic text-muted-foreground">
                &ldquo;{brief.quote}&rdquo;
                <span className="ml-1.5 not-italic text-caption text-gain">verified verbatim</span>
              </p>
            )}

            <div className="grid grid-cols-1 gap-3 border-t border-row-rule pt-3 md:grid-cols-2">
              {brief.segments.length > 0 && (
                <div>
                  <h3 className="mb-1.5 text-caption font-semibold uppercase tracking-caps text-muted-foreground">
                    Segments &amp; products
                  </h3>
                  <ul className="space-y-1.5">
                    {brief.segments.map((s, i) => (
                      <li key={i} className="leading-[1.5] text-foreground">
                        <span className="font-semibold">{s.name}:</span> {s.detail}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {brief.key_risks.length > 0 && (
                <div>
                  <h3 className="mb-1.5 text-caption font-semibold uppercase tracking-caps text-muted-foreground">
                    Structural risks
                  </h3>
                  <ul className="space-y-1.5">
                    {brief.key_risks.map((r, i) => (
                      <li key={i} className="leading-[1.5] text-muted-foreground">
                        <span className="font-semibold text-foreground">{r.risk}:</span> {r.detail}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </Widget>
  )
}
