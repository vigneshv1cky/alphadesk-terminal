import { Link } from "react-router-dom"
import { feedStates, headline } from "@/lib/newsFeedStatus"
import { useUserKeys } from "@/lib/queries"
import { cn } from "@/lib/utils"

/** What an EMPTY news window says about its sources (2026-12-12, the owner:
 * "I dont like situations like this", on a tile reading "0 headlines" because
 * the only keyed feed had been refused and the free sources were off). Shown
 * only when the whole window is empty, never for a quiet symbol: there it
 * would be noise. Each source on one line, the broken ones first, and the way
 * to the Account page where they are mended. */
export function NewsFeedStatus() {
  const { data } = useUserKeys()
  if (!data) return null
  const states = feedStates(data.keys, data.news_sources ?? [])
  return (
    <div className="max-w-[560px] px-3 pb-3 text-caption text-muted-foreground">
      <p className="mb-1.5 font-medium text-foreground">{headline(states)}</p>
      <ul className="space-y-1">
        {states.map(s => (
          <li key={s.provider} className="flex gap-3">
            <span className="w-[135px] shrink-0 text-foreground sm:w-[180px]">{s.label}</span>
            <span className={cn("min-w-0", s.kind === "problem" && "text-loss")}>{s.line}</span>
          </li>
        ))}
      </ul>
      <p className="mt-2">
        {data.locked ? (
          <>
            Keys and sources are set in the server&apos;s settings on this instance — change them there and restart the service (
            <Link to="/account" className="text-foreground underline underline-offset-2 hover:text-accent">view status on the Account page</Link>).
          </>
        ) : (
          <>
            <Link to="/account" className="text-foreground underline underline-offset-2 hover:text-accent">Mend them on the Account page</Link>
            {" "}(News &amp; transcripts, and News without a key).
          </>
        )}
      </p>
    </div>
  )
}
