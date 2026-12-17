import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { RefreshCw } from "lucide-react"
import { on, type AiAuditRow } from "@/lib/api"
import { useUserKeys } from "@/lib/queries"
import { newsTime } from "@/lib/newsClock"
import { Btn, Empty, Widget } from "@/components/terminal"
import { cn } from "@/lib/utils"

/** AI QUALITY LOG (/account, 2026-12-17, the owner): displays Pass / Warn / Fail
 * totals and every flagged problem logged by Layer-1 deterministic checks and
 * the Layer-2 independent cross-model auditor so AI defects can be inspected
 * and fixed at the root cause. */

const KIND_LABEL: Record<string, string> = {
  why_moving: "Why moving",
  catalyst: "Catalysts",
  ask_desk: "Ask AlphaDesk",
  earnings_prebrief: "Pre-earnings",
  earnings_reaction: "Post-earnings",
  company_brief: "Company brief",
}

function verdictPill(v: AiAuditRow["verdict"]) {
  if (v === "fail") return "bg-loss/15 text-loss border-loss/30"
  if (v === "warn") return "bg-warn/15 text-warn border-warn/30"
  return "bg-gain/15 text-gain border-gain/30"
}

export function AiAuditLogPanel() {
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const [filter, setFilter] = useState<"" | "fail" | "warn" | "pass">("")

  const q = useQuery({
    queryKey: ["ai-audit-log", filter],
    queryFn: ({ signal }) => on(signal).aiAuditLog({ verdict: filter || undefined, limit: 60 }),
    enabled: aiOn,
    staleTime: 15_000,
    retry: false,
  })

  if (!aiOn) return null

  const counts = q.data?.counts ?? { total: 0, pass: 0, warn: 0, fail: 0 }
  const rows = q.data?.rows ?? []

  return (
    <Widget
      span={12}
      title="AI quality log"
      subtitle="independent verification of AI briefs against raw filings, quotes and news"
      actions={(
        <Btn size="sm" variant="ghost" disabled={q.isFetching} onClick={() => void q.refetch()}>
          <RefreshCw className={cn("h-[12px] w-[12px]", q.isFetching && "animate-spin")} aria-hidden="true" />
          Refresh
        </Btn>
      )}
      toolbar={(
        <div className="flex flex-wrap items-center gap-1.5">
          {([
            ["", `All · ${counts.total}`],
            ["fail", `Fail · ${counts.fail}`],
            ["warn", `Warn · ${counts.warn}`],
            ["pass", `Pass · ${counts.pass}`],
          ] as [typeof filter, string][]).map(([id, label]) => (
            <Btn key={id || "all"} size="sm" variant="ghost" active={filter === id} onClick={() => setFilter(id)}>
              {label}
            </Btn>
          ))}
        </div>
      )}
    >
      {q.isPending ? (
        <Empty>loading audit log</Empty>
      ) : rows.length === 0 ? (
        <Empty>
          {filter ? `No ${filter} entries logged yet.` : "No AI briefs audited yet — verdicts log here automatically as briefs run."}
        </Empty>
      ) : (
        <div className="divide-y divide-row-rule">
          {rows.map(r => (
            <div key={r.id} className="px-3.5 py-2.5 text-body">
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                <span className={cn("rounded-xs border px-1.5 py-0.5 text-label font-semibold uppercase", verdictPill(r.verdict))}>
                  {r.verdict}
                </span>
                <span className="num font-bold tracking-ticker text-foreground">{r.symbol || "—"}</span>
                <span className="text-caption font-medium text-muted-foreground">
                  {KIND_LABEL[r.kind] ?? r.kind}
                </span>
                <span className="text-caption text-muted-foreground">
                  {r.writer_model} → {r.auditor_model}
                </span>
                <span className="ml-auto text-caption text-muted-foreground">
                  {newsTime(r.created_at)}
                </span>
              </div>
              {r.summary_snippet && (
                <p className="mt-1 truncate text-caption text-muted-foreground" title={r.summary_snippet}>
                  {r.summary_snippet}
                </p>
              )}
              {r.issues.length > 0 && (
                <ul className="mt-1.5 list-disc space-y-1 pl-4 text-body leading-[1.45] text-foreground">
                  {r.issues.map((iss, idx) => (
                    <li key={idx}>
                      <span className={cn("mr-1.5 text-caption font-semibold uppercase",
                        iss.severity === "high" ? "text-loss" : iss.severity === "medium" ? "text-warn" : "text-muted-foreground")}>
                        [{iss.severity} · {iss.category}]
                      </span>
                      {iss.detail}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      )}
    </Widget>
  )
}
