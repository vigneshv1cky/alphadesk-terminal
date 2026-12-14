import { useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Sparkles } from "lucide-react"
import { api, on, type CompanyBriefSource, type WeekAheadBrief } from "@/lib/api"
import { useUserKeys } from "@/lib/queries"
import { Btn, Widget } from "@/components/terminal"

/** ON-DEMAND WEEK AHEAD MACRO & CATALYST BRIEF (/calendars, 2026-12-13):
 * synthesizes this week's economic releases, US Treasury yields, major
 * upcoming earnings (with Est EPS / Est Rev), notable IPOs/splits, and macro
 * headlines into a chronological "What matters this week" brief. */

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

export function WeekAheadPanel({ span = 12 }: { span?: number }) {
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const [fresh, setFresh] = useState<WeekAheadBrief | null>(null)

  const cached = useQuery({
    queryKey: ["week-ahead-cached"],
    queryFn: ({ signal }) => on(signal).weekAheadCached(),
    enabled: aiOn,
    staleTime: 120_000,
    retry: false,
  })

  const gen = useMutation({
    mutationFn: (force: boolean) => api.weekAheadGenerate(null, force),
    onSuccess: data => setFresh(data),
  })

  const brief = fresh ?? cached.data?.brief ?? null
  const byId = useMemo(
    () => new Map((brief?.sources ?? []).map(s => [s.id, s])),
    [brief],
  )

  if (!aiOn) return null

  return (
    <Widget
      span={span}
      title="Week ahead brief"
      subtitle={brief
        ? `AI calendar summary · ${brief.start} to ${brief.end} · ${brief.counts.economic} econ · ${brief.counts.earnings} earnings${brief.cached ? " · cached" : ""} · no trade advice`
        : "economic releases, Treasury yields, major earnings and corporate actions in one brief"}
      actions={(
        <Btn
          size="sm"
          variant={brief ? "default" : "strong"}
          disabled={gen.isPending}
          onClick={() => gen.mutate(Boolean(brief))}
        >
          <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
          {gen.isPending ? "Building brief" : brief ? "Refresh brief" : "Week ahead brief"}
        </Btn>
      )}
    >
      <div className="p-3.5 text-emph">
        {gen.isError && (
          <p className="mb-2 text-body text-loss">
            Could not build week-ahead brief — {String((gen.error as Error)?.message ?? gen.error)}
          </p>
        )}
        {!brief ? (
          <p className="text-body text-muted-foreground">
            Click <span className="font-semibold text-foreground">Week ahead brief</span> to combine this week&apos;s economic releases, US Treasury curve, biggest upcoming earnings, splits, IPOs and macro headlines into a chronological preview.
          </p>
        ) : (
          <div className="space-y-3.5">
            {brief.headline && (
              <p className="text-figure font-semibold text-foreground">{brief.headline}</p>
            )}
            <p className="leading-[1.55] text-foreground">{brief.overview}</p>

            {brief.events.length > 0 && (
              <div className="space-y-2 border-t border-row-rule pt-3">
                {brief.events.map((ev, i) => (
                  <div key={i} className="flex flex-col gap-0.5 rounded border border-row-rule bg-panel/40 px-3 py-2 sm:flex-row sm:items-baseline sm:gap-3">
                    <div className="flex shrink-0 items-center gap-2 sm:w-[195px]">
                      <span className="rounded bg-foreground/10 px-1.5 py-0.5 text-caption font-medium text-muted-foreground">
                        {ev.category}
                      </span>
                      <span className="tnum text-caption text-muted-foreground">{ev.when}</span>
                    </div>
                    <div className="min-w-0 flex-1 text-body leading-[1.45] text-foreground">
                      <span className="font-semibold">{ev.title}:</span> {ev.why_it_matters}
                      <SourceChips ids={ev.source_ids} byId={byId} />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </Widget>
  )
}
