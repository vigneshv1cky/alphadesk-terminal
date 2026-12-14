import { useMemo } from "react"
import { X } from "lucide-react"
import type { CompanyBriefSource, NewsDigest } from "@/lib/api"
import { btnCls } from "@/components/terminal"

/** Collapsible cited digest strip displayed inside the News list when the
 * reader clicks "Digest feed" on any filtered news view or theme basket. */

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

export function NewsDigestBar({
  digest,
  error,
  onClose,
}: {
  digest: NewsDigest | null
  error?: string | null
  onClose: () => void
}) {
  const byId = useMemo(
    () => new Map((digest?.sources ?? []).map(s => [s.id, s])),
    [digest],
  )
  if (!digest && !error) return null

  return (
    <div className="border-b border-row-rule bg-panel/60 px-3.5 py-3 text-body">
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <span className="text-caption font-semibold uppercase tracking-caps text-muted-foreground">
          {digest
            ? `AI digest · ${digest.label} · ${digest.article_count} headlines${digest.cached ? " · cached" : ""}`
            : "AI digest"}
        </span>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close digest"
          className={btnCls({ icon: true, size: "sm" })}
        >
          <X className="h-[12px] w-[12px]" />
        </button>
      </div>
      {error ? (
        <p className="text-body text-loss">Could not digest feed — {error}</p>
      ) : digest ? (
        <div className="space-y-2">
          <p className="leading-[1.5] text-foreground">{digest.overview}</p>
          {digest.themes.length > 0 && (
            <ul className="space-y-1.5 border-t border-row-rule pt-2">
              {digest.themes.map((t, i) => (
                <li key={i} className="text-body leading-[1.45] text-foreground">
                  <span className="font-semibold">{t.theme}:</span> {t.detail}
                  {t.tickers.length > 0 && (
                    <span className="ml-1.5 text-caption font-medium text-muted-foreground">
                      ({t.tickers.join(", ")})
                    </span>
                  )}
                  <SourceChips ids={t.source_ids} byId={byId} />
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </div>
  )
}
