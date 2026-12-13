/** When a story published, as a headline row shows it (2026-09-17).
 *
 * ALWAYS SHOW THE DATE (2026-12-13, the owner: "I dont see the date for todays
 * and yesterdays new, show them instead of not showing for today and yesterday
 * for news"). Earlier versions omitted the date on today's stories ("5:13 PM
 * ET") and wrote "Yesterday" for the day before. Every row now carries its
 * New York calendar date alongside the time ("Dec 13 · 5:13 PM ET", adding
 * the year when it differs from the current New York year) so today's,
 * yesterday's and older stories all read on the same explicit date.
 * Everything is New York time, which is the clock the rest of the terminal
 * keeps; a reader in another zone sees the market's day, not their own.
 */

const ET = "America/New_York"

/** The New York calendar date of an instant, as YYYY-MM-DD. */
export function etDay(d: Date): string {
  // en-CA gives ISO order, which sorts and compares as a plain string.
  return d.toLocaleDateString("en-CA", { timeZone: ET })
}

export function newsTime(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return ""
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ""
  const time = d.toLocaleTimeString("en-US", { timeZone: ET, hour: "numeric", minute: "2-digit" })
  const sameYear = d.toLocaleDateString("en-US", { timeZone: ET, year: "numeric" })
    === now.toLocaleDateString("en-US", { timeZone: ET, year: "numeric" })
  const date = d.toLocaleDateString("en-US", {
    timeZone: ET, month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }),
  })
  return `${date} · ${time} ET`
}
