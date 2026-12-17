// AlphaDesk API client — same-origin; Basic Auth handled by the browser.

import { downloadName } from "./keyExport"

export interface Concern {
  claim: string
  evidence: string
}

export interface Rebuttal {
  rebuttal: string
  revised_score: number
  concede: boolean
}

export interface Debate {
  concerns?: Concern[]
  rebuttal?: Rebuttal
  fact_flags?: string[]
  arbiter_summary?: string
  critic_stance?: string
  counter_direction?: string
  counter?: string
  proposed_direction?: string
  final_direction?: string
  flipped?: boolean
}

export interface Brief {
  kind: string
  summary: string
  key_facts?: { fact: string }[]
}

// Actionable execution levels for a committed call (may be null if the desk
// couldn't set a coherent plan — the directional call still stands).
export interface Plan {
  entry: number
  target: number
  stop: number
  note: string
  hold: string // "single-day" | "multi-day"
}

// One open pick tracked live against the current price.

// One call in a symbol's timeline, with its outcome.


export interface EarningsRow {
  symbol: string
  /** THE FILING THIS ROW WAS BUILT FROM. Every row in the results feed comes
   * from one SEC filing — its accession and form — and the payload has carried
   * both all along while the table offered no way to open it. */
  accession?: string | null
  form?: string | null
  company_name?: string | null
  report_date: string
  session: string | null
  eps_estimate: number | null
  revenue_estimate?: number | null
  eps_actual?: number | null
  surprise_pct?: number | null
  market_cap?: number | null // biggest names first within a day group
  low_liquidity?: boolean | null // 20d avg $vol bar; null = unmeasurable
  /** Whether the company has named its report time. False while the date is
   * still the calendar's projection from the prior year. */
  confirmed?: boolean | number | null
  /** Analysts behind the EPS estimate. */
  estimate_count?: number | null
  /** Which calendars listed it, comma-joined: nasdaq, finnhub, alphavantage. */
  sources?: string | null
  /** When the actual EPS was FIRST seen here (ISO) — the surprise's age. */
  actual_at?: string | null
  /** EDGAR's acceptance of the earnings 8-K (ISO) — the report is out. */
  released_at?: string | null
  run_at?: string | null // day-group key for upcoming reporters
  public_at?: string | null // when the report goes public (BMO/DAY 9:30, AMC 16:00 ET)
  pre_report_close?: number | null
  implied_move_pct?: number | null // options-implied move — the market's own expectation
  // NOTE: post-report drift (move_*_pct) and desk engagement are gone. Both
  // came from tables the retired trading engine wrote; nothing populates them.
  /** The report sits on the day its results 8-K was filed, not the vendor's date. */
  date_from_edgar?: boolean
  /** A results 8-K landed days before this still-to-come report — preliminary
   * or restated figures, not this quarter — so the date was left alone. */
  earlier_release_on?: string | null
  earlier_release_form?: string | null
  /** No calendar vendor listed it; the row is the results 8-K alone. */
  edgar_only?: boolean
  released_on?: string | null
  /** One vendor's "actual" that is exactly its estimate, with no SEC filing
   * behind it: a placeholder, not shown as an actual; the report stays pending. */
  placeholder_actual?: number | null
  placeholder_source?: string | null
  /** "primary" (the company's exchange listing), "secondary" (its warrants,
   * preferreds, another class) or "otc". The calendar hides the last two by default. */
  listing?: "primary" | "secondary" | "otc"
  session_predicted?: "BMO" | "AMC" | null
  /** How many of the company's recent same-day releases the prediction rests on. */
  session_basis?: number | null
  eps_estimate_unadjusted?: number | null
  split_note?: string | null
  actual_basis?: string | null
  actual_source?: string | null
  /** The day and instant EDGAR accepted the results 8-K — later than the
   * release when the company filed days after it. */
  filed_on?: string | null
  filed_at?: string | null
  vendor_date?: string
  /** The session the vendor listed, when the company's announcement named another. */
  vendor_session?: string | null
  /** The company's own press release naming the report date (and, when it
   * says so, the session) — what dated this row over the vendor's projection. */
  announcement?: EarningsAnnouncement | null
  /** What DATES this row, strongest first: "reported" (the results are out),
   * "announced" (the company's own press release named the day), "vendors"
   * (two or more calendars agree) or "one_vendor" (one said so and nothing
   * checked it). Each day is ordered by this. */
  evidence?: "reported" | "announced" | "vendors" | "one_vendor"
  /** How many calendars listed this report. */
  vendor_count?: number
  /** How far the price has moved since the report, in percent. Measured
   * from the last close before the results could be read: the prior session
   * for a morning report, the report day's own close for one after the bell.
   * Live while the reacting session trades, fixed at its close once it ends. */
  move_pct?: number | null
  /** The best and worst the price reached in that same window, off the same
   * baseline. Neither is clamped at zero: a stock that gapped down and never
   * traded back through the baseline has a negative best, which is the point. */
  move_high_pct?: number | null
  move_low_pct?: number | null
  /** Twenty-session annualised volatility, percent, from the user's chart vendor. */
  volatility?: number | null
  /** Twenty-session average dollar volume a day. */
  liquidity?: number | null
}

// A pick as shown in the Sessions view (decision + lifecycle + outcome).
export interface SessionPick {
  id: number
  ts: string
  symbol: string
  direction: "LONG" | "SHORT"
  edge: string | null
  verdict: string | null
  approved: number
  adjusted_score: number | null
  confidence: number
  session: string
  horizon_days: number
  plan_entry: number | null
  plan_target: number | null
  plan_stop: number | null
  plan_note: string | null
  entry_price: number | null
  alpha_net: number | null
  graded_at: string | null
  exit_ts: string | null
  exit_reason: string | null
  exit_return_pct: number | null
}

export interface SessionAgg {
  n: number
  open: number
  graded: number
  wins: number
  avg_alpha: number | null
}

export interface Quote {
  /** Which live feed priced it: "sip" on a real-time plan, "iex" on a free key. */
  feed?: "sip" | "iex"
  realtime?: boolean
  symbol: string
  name: string
  exchange: string | null
  currency: string
  price: number
  change: number
  change_pct: number | null
  previous_close: number | null
  /** What the change above is measured from: the previous close inside the
   * regular session, the session's own close once it has ended and the
   * price is an extended-hours print. */
  change_from?: number | null
  /** The extended-hours print, when one exists: its price, its move from the
   * close it is measured against, and when it was struck. */
  extended_hours?: { price: number; change_pct: number; from_close: number; as_of: string } | null
  open: number | null
  bid: number | null
  ask: number | null
  bid_size: number | null
  ask_size: number | null
  day_low: number | null
  day_high: number | null
  week52_low: number | null
  week52_high: number | null
  volume: number | null
  avg_volume: number | null
  market_cap: number | null
  enterprise_value: number | null
  pe_forward: number | null
  pe_trailing: number | null
  peg: number | null
  price_to_sales: number | null
  price_to_book: number | null
  beta: number | null
  eps_ttm: number | null
  dividend_yield: number | null
  target_mean: number | null
  target_low: number | null
  target_high: number | null
  analyst_rating: string | null
  analyst_count: number | null
  exchange_name?: string | null
  quote_source?: string | null
  as_of?: string | null
  dividend_rate?: number | null
  ex_dividend_date?: string | null
  earnings_date?: string | null
  /** The last fiscal year end, a date; names the fiscal quarters. */
  fiscal_year_end?: string | null
}

export interface MoverRow {
  symbol: string
  /** From the cached Alpaca asset list. Null when unknown — a blank cell beats
   * repeating the ticker that is already in the column beside it. */
  name?: string | null
  price: number | null
  change_pct: number | null
  volume: number
  /** Recent closes, coarse (15-minute bars). Empty when the feed had too
   * little to draw — the row then renders without a spark rather than with a
   * flat line, which would read as "no movement" instead of "no data". */
  spark: number[]
}

export interface Movers {
  most_active: MoverRow[]
  gainers: MoverRow[]
  losers: MoverRow[]
}

/** One day of the week strip. Present even when empty — seven cells is what
 * makes the strip read as a week. */
export interface EarningsDay {
  date: string
  weekday: string
  count: number
  rows: EarningsRow[]
}

export interface EarningsAnnouncement {
  url: string
  published_at: string
  source?: string | null
  /** "stated" when the release names the session, "call time" when a
   * conference call before 9:30 or from 16:00 ET implies it. */
  basis?: string | null
  /** The sentence that names the date, as the release worded it. */
  sentence?: string | null
}

/** One company's reports in the reader's calendar vendors, four months
 * either side of today, dated as the week view dates them — the calendar's
 * symbol filter. `pick` is the report nearest today. */
export interface EarningsFindReport {
  report_date: string
  session: string | null
  confirmed: boolean
  eps_estimate: number | null
  eps_actual: number | null
  released_at: string | null
  released_on: string | null
  vendor_date?: string | null
  edgar_only: boolean
  date_from_edgar?: boolean
  earlier_release_on?: string | null
  earlier_release_form?: string | null
  announcement?: EarningsAnnouncement | null
}
export interface EarningsFind {
  symbol: string
  company_name: string | null
  listed: boolean
  reports: EarningsFindReport[]
  pick: string | null
  start: string
  end: string
}

export interface EarningsWeek {
  start: string
  end: string
  today: string
  days: EarningsDay[]
  /** Lookups still running in the background for a busy week: companies whose
   * usual report time, and whose press releases, are not in yet. */
  pending?: { timing?: number; announcements?: number }
  /** "edgar" for a SEC-filings-only week; "hybrid" (2026-12-13) when past
   * days are SEC-filed results and today/future days include expected
   * reporters from connected calendars and press releases, still with no
   * consensus estimates. */
  source?: "edgar" | "hybrid"
  /** The reader's connected calendar vendors. Empty means this week was built
   * from SEC filings alone — see below. */
  calendar_vendors?: string[]
  /** False when no calendar vendor is connected: the week is COMPLETE about
   * what has reported (a results filing is mandatory and EDGAR is keyless)
   * and SILENT about what is coming, because no filing announces a future
   * date. The page must say so — an unexplained empty run of future days
   * reads as "nothing is due". */
  forward_available?: boolean
}


/** One reported quarter — the EPS chart's dots. */
export interface ReportHistoryRow {
  date: string
  period_end?: string | null
  date_kind?: "report" | "period_end"
  eps_estimate: number | null
  eps_actual: number | null
  surprise_pct: number | null
}

/** The company's reported record, all code-fetched facts. Every field is
 * best-effort: a company no connected vendor describes returns just the symbol. */
export interface EarningsContext {
  symbol: string
  report_history?: ReportHistoryRow[]
  beat_streak?: string
  revenue_qoq_pct?: number
  revenue_last4_bn?: number[]
  net_income_last4_bn?: number[]
  next_q_eps_estimate?: number
  estimate_30d_change_pct?: number
  revisions_30d?: { up: number; down: number }
}

/** One report in the record. `upcoming` rows carry estimates only; a past
 * revenue ESTIMATE is not on any free source, so that field is filled for
 * the upcoming report alone. Revenue is raw dollars. */
export interface EarningsHistoryRow {
  /** The report date, or — when `date_kind` is "period_end" — the quarter
   * end a vendor dates its rows by (Finnhub does). */
  date: string
  period_end?: string | null
  date_kind?: "report" | "period_end"
  upcoming: boolean
  eps_estimate: number | null
  eps_actual: number | null
  surprise_pct: number | null
  revenue: number | null
  revenue_estimate: number | null
}

export interface EarningsHistory {
  symbol: string
  reports: EarningsHistoryRow[]
}

/** One earnings document on record. `kind` on the listing says what the
 * source serves: a results press release the company filed (free, EDGAR)
 * or a recorded call from a keyed vendor. */
export interface TranscriptRow {
  id: string
  date: string | null
  title: string
  period_end: string | null
  url: string | null
  /** Where this document came from — the transcript vendor, "edgar" for a
   * results release, or "news" for a call transcript the reader's own news
   * feed published. On every row, not just the borrowed ones: marking only
   * some implies the rest are something else by omission. */
  from?: string
  /** "call" on a news-sourced recorded call, so a mixed list can say which
   * rows are calls and which are releases. */
  kind?: "release" | "call"
  source?: string | null
}

export interface TranscriptList {
  symbol: string
  provider: string
  kind: "release" | "call"
  transcripts: TranscriptRow[]
  error?: string
  /** Why the vendor gave nothing, when the list was filled from elsewhere. */
  note?: string
}

export interface TranscriptDoc extends TranscriptRow {
  /** The company's own guidance SENTENCES from this document, verbatim and in
   * the order it wrote them — never parsed into figures, because a bare number
   * drops the conditions its sentence carries. Each is re-checked as a
   * substring of `text` before it is sent. */
  guidance?: string[]
  symbol: string
  provider: string
  kind: "release" | "call"
  text: string
}

/** Analyst consensus band for one period. These are FORECASTS — the one place
 * the terminal shows one — and render labelled as consensus. */
export interface InsightBand {
  analysts: number | null
  avg: number | null
  low: number | null
  high: number | null
}

export interface EarningsInsights {
  symbol: string
  periods: {
    period: string
    label: string
    eps: InsightBand | null
    revenue: InsightBand | null
  }[]
}

/** One row of the symbol picker. Exchange and asset class come from the cached
 * Alpaca asset list, so they describe what this terminal can actually render. */
export interface SymbolHit {
  symbol: string
  name: string | null
  exchange: string | null
  asset_class: string | null
}

/** "half" is for the foreign private issuers that file six-month interim
 * figures on a 6-K and nothing quarterly at all — a half-year is neither a
 * quarter nor a year and must not be folded into either. */
export type MetricPeriod = "quarterly" | "half" | "annual"
export type MetricStyle = "bars" | "line" | "area"

export interface FundamentalMetric {
  id: string
  label: string
  group: string
  unit: "currency" | "eps"
}

export interface Fundamentals {
  symbol: string
  period: MetricPeriod
  /** Only metrics upstream actually reports for this company — a menu entry
   * that would draw an empty line is not offered at all. */
  metrics: FundamentalMetric[]
  series: Record<string, { t: string; v: number }[]>
  /** "us-gaap" or "ifrs-full" — which taxonomy the filer tags under. */
  taxonomy?: string
  /** The currency the company REPORTS in, counted off its own filings. Not
   * always USD even under US-GAAP: Alibaba files renminbi and VinFast dong. */
  currency?: string
}

/** Crypto rows reuse MoverRow: same columns, same renderer. `all` is the
 * configured order rather than a ranking — the unsorted view. */
export interface CryptoMovers {
  all: MoverRow[]
  most_active: MoverRow[]
  gainers: MoverRow[]
  losers: MoverRow[]
}

/** A curated basket. Server-side config: nothing here is scored or ranked,
 * and `symbols` is in the order it was written. */
export interface Theme {
  id: string
  label: string
  /** The kind of news that moves the basket's members together (2026-09-18). */
  why?: string | null
  symbols: string[]
  /** The reader made it (2026-09-18); curated baskets carry no flag. */
  mine?: boolean
}

/** One contract. No implied_volatility and no greeks: the feed returns both as
 * null on this entitlement, so they are absent rather than columns of dashes.
 * `mid` is null unless BOTH sides quote — a mid off a one-sided book is an
 * invented price, not a wide one. */
export interface OptionRow {
  symbol: string
  strike: number
  bid: number | null
  ask: number | null
  last: number | null
  mid: number | null
  open_interest: number
  bid_size?: number | null
  ask_size?: number | null
  /** Contracts traded in the chain's latest session (0 when none). */
  volume?: number
  /** Last against the previous session's close, percent. */
  change_pct?: number | null
  /** Percent: 32.0 is 32%. */
  implied_volatility?: number | null
  delta?: number | null
  gamma?: number | null
  theta?: number | null
  vega?: number | null
  rho?: number | null
}

/** One big order on the options tape (ingest/options_flow.py): the prints
 * on one contract in the same millisecond, merged. */
export interface OptionFlowTrade {
  t: string
  ticker: string
  contract: string
  underlying: string
  expiry: string
  type: "call" | "put"
  strike: number
  dte: number | null
  price: number
  size: number
  premium: number
  exchange: string | null
  /** At the ask, the bid or between — null when the trade was not seen close
   * enough to its quote to know. */
  side: "ask" | "bid" | "mid" | null
  /** Where the fill sat in the spread, 0 (bid) to 1 (ask). */
  fill: number | null
  bid: number | null
  ask: number | null
  volume: number | null
  open_interest: number | null
  /** The stock's price at the order's minute. */
  stock: number | null
  exchanges: string[]
  /** OPRA condition codes, and the same in words. */
  conditions: string[]
  code: string
  prints: number
  /** sweep, multi-leg, stock-tied, auction, cross, floor, extended, late, size>OI */
  flags: string[]
  /** Of the contract's volume seen live today, the share filled at the ask
   * and at the bid; null until any is seen. */
  ask_share: number | null
  bid_share: number | null
  share_contracts: number
}
export interface OptionFlow {
  symbols: string[]
  trades: OptionFlowTrade[]
  errors?: Record<string, string>
  /** When this reader's capture began: sides are known only after it. */
  live_since: string
  contracts: number
  feed?: "opra" | "indicative"
  session?: string
  min_premium: number
}

export interface OptionChain {
  symbol: string
  expiry: string
  /** "opra" on a real-time options plan, "indicative" (delayed) otherwise. */
  feed?: "opra" | "indicative"
  realtime?: boolean
  calls: OptionRow[]
  puts: OptionRow[]
}

export interface TapeEntry {
  symbol: string
  label: string
  price: number
  change_pct: number
}

export interface SystemInfo {
  /** Reader-scoped since 2026-09-18: the operator's telemetry (uptime, EDGAR
   * pacing, plugin seams, other readers' live connections) is no longer
   * returned, and the System health page that printed it is gone. */
  market: string
  news: {
    last_article_at: string | null
    articles_today: number
  }
  providers?: {
    available: Record<string, string[]>
  }
}

export interface NewsExplain {
  article_id: string
  model: string
  cached?: boolean
  plain_english: string
  key_facts: string[]
  jargon: { term: string; meaning: string }[]
  primary_tickers: string[]
}

export interface ExtractedRelease {
  symbol: string
  found: boolean
  form?: string | null
  filed_on?: string | null
  accession?: string | null
  source_url?: string | null
  period_label?: string | null
  currency?: string
  items?: { label: string; value: string; prior?: string | null; quote: string }[]
  guidance?: { label: string; value: string; quote: string }[]
  model?: string
  cached?: boolean
  note?: string | null
}

export interface FilingExplain {
  accession: string
  url: string
  form: string
  model: string
  cached?: boolean
  category: string
  plain_english: string
  dilution: { present: boolean; summary: string | null; quote: string | null }
  key_facts: { fact: string; quote: string }[]
  jargon: { term: string; meaning: string }[]
}

export interface MoverBriefSource {
  id: string
  kind: "news" | "filing"
  label: string
  title: string
  url: string
  at: string
  article_id?: string
  accession?: string
}

export interface DilutionFlag {
  present: boolean
  label: string
  form?: string
  date?: string
  url?: string
}

export interface MoverBrief {
  symbol: string
  has_catalyst: boolean
  catalyst_tag?: "halt" | "dilution" | "catalyst" | "filing" | "no_news" | null
  dilution_flag?: DilutionFlag | null
  summary: string
  timing?: string | null
  why_direction?: string | null
  bullets: { text: string; source_ids: string[] }[]
  sources: MoverBriefSource[]
  news_count: number
  filing_count: number
  model?: string
  cached?: boolean
}

/** A 401 from any DATA route means the session ended (or never was) on a
 * gated instance — one event, and the shell swaps to the login screen. The
 * auth routes themselves are excluded: a wrong password is a form error,
 * not a session ending. */
function noteUnauthorized(path: string, status: number) {
  if (status === 401 && path.startsWith("/api") && !path.startsWith("/api/auth")) {
    window.dispatchEvent(new Event("alphadesk:unauthorized"))
  }
}

/** A failed request, with the status a caller may branch on — a 404 is
 * an answer ("nothing there"), a 503 is not. */
export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

/** The server wants a fresh sign-in before it will hand over the keys
 * (HTTP 403 with `reauth`, 2026-10-02) — not a failure to retry, an instruction. */
export class ReauthRequired extends Error {}

/** What a panel shows when no data vendor the user connected serves it
 * (HTTP 428 from the server, 2026-09-13): the surface, which vendors would
 * fill it with their plan tier and signup link, and which of the user's own
 * vendors refused it on plan. AlphaDesk carries no market data of its own. */
export interface KeyPromptBody {
  surface: string
  label: string
  signed_in: boolean
  refused: string[]
  /** Labels of the reader's OWN vendors that carry this surface — they were
   * asked, so the panel must not offer them as something to connect. */
  connected?: string[]
  vendors: { name: string; label: string; tier: "free" | "paid"; signup: string; needs_secret: boolean; have?: boolean }[]
}

export interface DataVendors {
  connected: string[]
  vendors: {
    name: string; label: string; signup: string; needs_secret: boolean; note: string
    /** False for a SCRAPED source: read off a public page, no key to paste,
     * switched on with a button, and asked only after every keyed vendor. */
    official?: boolean
    /** Scraped sources only: what switching this on would actually give you,
     * given the vendors you have keyed. A keyed vendor is always asked
     * first, so a source whose every surface is already covered can never
     * answer — and the switch should say so rather than imply otherwise. */
    coverage?: {
      only_source_for: string[]
      already_covered: { surface: string; vendors: string[] }[]
      /** Surfaces that ask EVERY connected vendor and merge the answers, so
       * this source contributes beside the ones you pay for rather than
       * being shut out by them. */
      contributes_alongside?: { surface: string; vendors: string[] }[]
    }
    serves: { surface: string; label: string; tier: "free" | "paid" }[]
    /** What the connected key's plan delivers; Alpaca only. */
    plan?: {
      realtime: boolean; stocks: "sip" | "iex"; options: "opra" | "indicative" | null; chart_delay_minutes: number
      /** Why the key is not on the paid plan: "auth" = the key itself was refused
       * (revoked, wrong account, paper account); "plan" = a good key without the
       * entitlement. Null on a paid key (2026-12-07). */
      refused?: "auth" | "plan" | null
    } | null
  }[]
}

/** A catalyst: something that happened, with its own clock (2026-09-22).
 * Four feeds share this shape so one tape can show them together. */
export interface CatalystRow {
  /** Which feed it came from: filings, halts, government, social. */
  feed: "filings" | "halts" | "government" | "social"
  /** What kind of thing happened, in the source's own words ("8-K",
   * "SCHEDULE 13D", "Volatility pause", "Proposed Rule", "Post"). */
  kind: string
  /** The one-line record. Never a summary written here. */
  title: string
  /** When, ISO. Read `precision` before comparing two of these. */
  at: string
  /** "second" is a real moment; "day" means the source publishes once a day
   * and the event usually happened earlier. */
  precision: "second" | "day"
  /** Tickers the SOURCE tied to it — never read out of free text. */
  symbols: string[]
  url: string | null
  /** Who published it, for the row's provenance line. */
  via: string | null
  /** Present when the row must not be acted on as stated (social). */
  trust?: string | null
}

export interface CatalystFeed {
  rows: CatalystRow[]
  /** Feeds that could not be read, and why — never shown as "nothing
   * happened". */
  unavailable: Record<string, string>
}

/** /api/halts — the exchange stopped a stock, at the time it states. No
 * vendor in the catalogue sells this, so it is the scraped Nasdaq source or
 * nothing. */
export interface HaltRow {
  symbol: string
  name: string | null
  market: string | null
  /** The exchange's code, and its published wording where one exists. A code
   * nobody publishes stays a code and `reason` is null. */
  reason_code: string | null
  reason: string | null
  /** New York wall clock, with the zone stated separately. */
  halted_at: string
  timezone: string
  resumption_quote_at: string | null
  resumption_trade_at: string | null
  /** False while the exchange has named no resumption — still stopped. */
  resumed: boolean
  /** Whether the halt began in this session. */
  today: boolean
  /** A halt from an earlier day that has not resumed: a SUSPENSION, not a
   * pause. Most unresumed rows are these — measured, 12 of 14, going back to
   * 2019 — so counting them as stocks stopped right now is wrong by an order
   * of magnitude. */
  standing: boolean
}

/** /api/filings/feed — what the market just filed, newest first, with
 * EDGAR's own acceptance time. Keyless. */
export interface FilingFeedRow {
  form: string
  company: string
  cik: string | null
  /** "filer" or "subject": a stake is listed under both, and the subject is
   * the company whose stock moves. */
  role: string | null
  filed_at: string
  accession: string | null
  url: string | null
  symbols: string[]
  group: string
  /** An 8-K's item numbers with EDGAR's OWN descriptions — "3.01 Notice of
   * Delisting…", "4.02 Non-Reliance on Previously Issued Financial
   * Statements". The registrant picks these from the SEC's fixed list and
   * files them under signature, so they are a record of what kind of event
   * this is, not our reading of it. Empty for a form that carries no items
   * (a 13D, an S-1), which is what that form is rather than a gap. */
  items?: { number: string; label: string }[]
}
export interface FilingFeed {
  filings: FilingFeedRow[]
  groups: Record<string, string>
  /** Registrants the SEC lists no ticker for, counted rather than hidden. */
  unlisted_hidden: number
  unavailable: Record<string, string>
  count: number
}

/** /api/gov/feed — agency rulemaking, the Fed's own announcements, Treasury
 * auctions. Keyless public government data, not scraped. */
export interface GovEvent {
  source: "agencies" | "fed" | "treasury"
  kind: string
  title: string
  at: string
  /** "day" means the source publishes once a day and the event happened at
   * or before the stamp — never treat it as a moment. */
  at_precision: "day" | "second"
  url: string | null
  agencies?: string[]
  abstract?: string | null
  rate?: number | null
}
export interface GovFeed {
  events: GovEvent[]
  sources: Record<string, string>
  unavailable: Record<string, string>
  count: number
}

/** /api/social/posts — a post from the social source, which is the one feed
 * anyone can write into. It carries NO ticker on purpose: a ticker inside a
 * post is the author's claim about which company it concerns. */
export interface SocialPost {
  at: string
  text: string
  url: string | null
  account: string | null
  platform: string | null
  /** Where it was read from — a third-party mirror, not the platform. */
  via: string | null
  /** Why it must not be acted on as stated. */
  trust: string | null
  /** A media-only post — a picture or video with no caption. The row says so
   * rather than being dropped, so "he did not post" and "he posted a photo"
   * stop looking alike. We do not fetch the media. */
  no_text?: boolean
  /** repost | media | link | text — the post's own shape, never its topic. */
  kind?: "repost" | "media" | "link" | "text"
}

export class NeedsKeyError extends ApiError {
  prompt: KeyPromptBody
  constructor(prompt: KeyPromptBody) {
    super(`${prompt.label} needs a data key`, 428)
    this.prompt = prompt
  }
}

export const isNeedsKey = (err: unknown): err is NeedsKeyError => err instanceof NeedsKeyError

async function get<T>(path: string): Promise<T> {
  // A signal left by on() immediately before this call, consumed once. See
  // the note beside on() for why it is one-shot.
  const signal = nextSignal
  nextSignal = undefined
  const res = await fetch(path, { signal })
  if (!res.ok) {
    noteUnauthorized(path, res.status)
    // The server's own sentence when it wrote one — "Your polygon plan does
    // not include 1 sec bars: …" beats "/api/chart/NVDA: 402".
    let detail = ""
    let body: { detail?: unknown } | null = null
    try { body = await res.json() } catch { /* not JSON */ }
    const needs = (body?.detail as { needs_key?: KeyPromptBody } | undefined)?.needs_key
    if (res.status === 428 && needs) throw new NeedsKeyError(needs)
    if (typeof body?.detail === "string") detail = body.detail
    throw new ApiError(detail || `${path}: ${res.status}`, res.status)
  }
  return res.json() as Promise<T>
}

// ── Human decision support (Phase 0) ────────────────────────────────────────

export interface ChartBar {
  t: string
  o: number
  h: number
  l: number
  c: number
  /** Bar volume. Optional: a response cached before this field existed has no
   * `v`, and the histogram treats that as zero rather than crashing. */
  v?: number
}

/** OHLC + indicator series for the decision chart.
 *
 * `indicators_reliable` is NOT cosmetic. Alpaca's free IEX feed carries a few
 * percent of consolidated volume, so an illiquid name's "1-minute" series can
 * be a handful of prints stretched over days — and it renders identically to a
 * real one. Never draw RSI/MACD without surfacing this. */
/** 1D and 5D come off the minute feed; everything longer off daily bars,
 * because the minute feed only reaches about 30 days. The server owns this
 * mapping (ingest/prices.CHART_RANGES) so the two cannot disagree. */
export type ChartRange = "1D" | "5D" | "1M" | "3M" | "6M" | "YTD" | "1Y" | "5Y" | "MAX"

/** The company behind a symbol — ingest/company. `edgar` is the SEC
 * registrant record; `tenk` carries the latest 10-K's Business and
 * Properties sections verbatim; `profile` and `officers` are the profile
 * feed's. Any of them may be null when that source does not know the symbol. */
export interface CompanyAddress { street: string | null; city: string | null; state: string | null; zip: string | null; country: string | null }
export interface CompanyProfile {
  symbol: string
  name: string
  edgar: {
    cik: string; legal_name: string | null; sic: string | null; sic_description: string | null
    /** Files 20-F/40-F rather than 10-K — on a US exchange, an ADR. */
    foreign_private_issuer: boolean
    state_of_incorporation: string | null; fiscal_year_end: string | null
    entity_type: string | null; filer_category: string | null; phone: string | null
    website: string | null; investor_website: string | null
    exchanges: string[]; tickers: string[]
    former_names: { name: string; from: string | null; to: string | null }[]
    business_address: CompanyAddress | null; mailing_address: CompanyAddress | null
  } | null
  profile: {
    name: string | null; summary: string | null; sector: string | null; industry: string | null
    description: string | null; circulating_supply: number | null; start_date: string | null
    expiry: string | null; open_interest: number | null; underlying: string | null
    employees: number | null; website: string | null; investor_website: string | null; phone: string | null
    address: CompanyAddress; exchange: string | null; currency: string | null
    market_cap: number | null; quote_type: string | null
  } | null
  officers: { name: string; title: string | null; age: number | null; year_born: number | null; total_pay: number | null }[]
  /** The latest ANNUAL report: a 10-K, or a foreign private issuer's 20-F,
   * whose business and property sections carry other item numbers. */
  tenk: {
    accession: string; filing_date: string; url: string
    form?: string
    business_item?: string; properties_item?: string
    business: string | null; business_truncated: boolean
    properties: string | null; properties_truncated: boolean
    /** Set when the ticker moved to a successor registrant that has filed
     * no annual report yet: the report is the predecessor's. */
    predecessor?: { cik: string; name: string } | null
  } | null
  /** Where to read further, for every profile: filings index, official
   * site, investor page, coin trackers, a neutral reference. */
  sources: { label: string; url: string }[]
  /** An authored note for an index, contract or pair no feed describes. */
  reference: { name: string; what: string; publisher: string; url: string; sources: { label: string; url: string }[] } | null
  /** FETCHED outside sources: the SEC's structured facts (registrants),
   * */
  financials: {
    as_of: string | null
    items: Record<string, { val: number; end: string; fy: number | null; accn: string | null; unit: string; concept: string }>
    shares_outstanding: { val: number; end: string; accn: string | null } | null
    source_url: string
    /** The predecessor registrant's facts, for a successor with none yet. */
    predecessor?: { cik: string; name: string } | null
  } | null
}

export interface IntervalSpec {
  id: string
  label: string
  unit: "Sec" | "Min" | "Hour" | "Day" | "Week" | "Month"
  n: number
  max_days: number | null
}
export interface ChartCapabilities { provider: string; intervals: IntervalSpec[]; refused: string[] }

export interface ChartSeries {
  symbol: string
  /** The bar interval actually served — may be coarser than the one asked
   * for, when the range outruns it. See ingest/prices.resolve_interval. */
  interval?: string
  interval_label?: string
  interval_requested?: string | null
  /** Which intervals this RANGE may offer. Decided by the server, which owns
   * the range/interval mapping, so the toolbar can render it without keeping a
   * second copy of the policy that could drift. */
  intervals?: string[]
  range?: string | null
  /** Which tape served the bars: the consolidated tape or IEX. Part of the
   * series identity on the client, so a switch is a new series rather than
   * a silent rescale, and sent back on page requests. */
  source?: "tape" | "iex" | null
  /** On a history page: the server cut this page at its source's floor;
   * there is nothing before it. */
  history_end?: boolean
  /** With `history_end`: why — the feed's reach at this interval. */
  history_note?: string
  /** Set when the reader's plan refused the bar asked for and a coarser
   * one was served instead — the sentence to show them. */
  plan_note?: string | null
  /** False when the bars stop short of now: a free Alpaca key's consolidated
   * bars end `delay_minutes` ago. */
  realtime?: boolean
  delay_minutes?: number
  /** While delayed: one exchange's closes after the last bar — a dashed
   * provisional line, never bars. See lib/provisional. */
  provisional?: { t: string; c: number }[]
  bars: ChartBar[]
  rsi_9: (number | null)[]
  macd: (number | null)[]
  macd_signal: (number | null)[]
  macd_hist: (number | null)[]
  thresholds: { rsi_oversold: number; rsi_overbought: number }
  bar_count: number
  sessions: number
  coverage: number
  median_gap_min: number | null
  indicators_reliable: boolean
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })
  if (!r.ok) {
    noteUnauthorized(path, r.status)
    const detail = await r.json().catch(() => null)
    throw new Error(detail?.detail ?? `${r.status} ${r.statusText}`)
  }
  return r.json() as Promise<T>
}

async function put<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })
  if (!r.ok) {
    noteUnauthorized(path, r.status)
    const detail = await r.json().catch(() => null)
    throw new Error(detail?.detail ?? `${r.status} ${r.statusText}`)
  }
  return r.json() as Promise<T>
}

async function del<T>(path: string): Promise<T> {
  const r = await fetch(path, { method: "DELETE" })
  if (!r.ok) {
    noteUnauthorized(path, r.status)
    const detail = await r.json().catch(() => null)
    throw new Error(detail?.detail ?? `${r.status} ${r.statusText}`)
  }
  return r.json() as Promise<T>
}

/** One numbered item the answer cited, resolved server-side back to the
 * stored record — an article or a calendar row, never a URL the model made
 * up. `url` is empty for earnings citations (they came from our own
 * calendar, not a link). */
export interface ScreenerCitation {
  kind: "article" | "earnings"
  symbol: string
  claim: string
  title: string
  url: string
  source: string
}

/** One row of the window inventory. Deliberately carries NO score and NO
 * digest: the list is unranked and un-narrated — nothing here writes about
 * it (2026-09-17: no model runs in AlphaDesk at all). */
/** One story from the window's reading list — deduped server-side, with the
 * article's FULL ticker list and the provider's summary text. Sentiment and
 * category come from the enrichment pipeline and are absent until it has
 * processed the article. */
export interface NewsArticle {
  article_id: string
  /** Why the story is listed: on a coin's panel "coin", "crypto stock",
   * "crypto" or "rates" (alphadesk/cryptonews.py); in a search "related" —
   * found by meaning, not by its words (alphadesk/semantic.py). */
  why?: string
  title: string
  summary: string | null
  source: string | null
  url: string
  published_at: string | null
  tickers: string[]
  /** The feed's article image and byline — null on articles stored before
   * the pipeline carried them, and on feeds that don't. */
  image_url?: string | null
  author?: string | null
  /** Full article text, plain (sanitized at ingest) — from a licensed feed,
   * or read once from the linked page when the reader switched page reading on. */
  body?: string | null
  /** "page" when the text was read from the story's own URL on open. */
  body_from?: "page" | null
  /** The list carries no text: whether the story has it, fetched on open. */
  has_body?: boolean
  /** Which of the reader's feeds delivered it ("alpaca", "polygon") — empty
   * on articles stored before 2026-09-14. */
  feeds?: string[]
}


export interface FilingRow {
  accession: string
  symbol: string
  cik: string
  form: string
  filing_date: string
  report_date: string | null
  primary_doc: string
  url: string
  /** Whether it is a document with text to quote: a narrative form (10-K, 10-Q,
   * 8-K, amendments, 20-F, 6-K, proxy) is readable; an ownership form
   * (3, 4, 5, 144, 13D/13G) is an XML table and only opens on EDGAR. */
  readable: boolean
}

/** A cash dividend on record. Only the ex-date and amount are guaranteed;
 * the other dates are present when a source that carries them contributed
 * (see `CorporateActions.sources`) and null otherwise — never estimated. */
export interface DividendRow {
  ex_date: string
  /** As declared: what a holder was paid per share that day. */
  amount: number | null
  /** Per today's share, restated through every later split. */
  adjusted_amount: number | null
  currency: string | null
  declaration_date: string | null
  record_date: string | null
  payment_date: string | null
}

export interface SplitRow {
  date: string
  /** Shares before and after: 1 → 4 for a four-for-one, 10 → 1 for a reverse. */
  from: number | null
  to: number | null
}

export interface CorporateActions {
  symbol: string
  dividends: DividendRow[]
  splits: SplitRow[]
  /** Every source that contributed, primary first. */
  sources: string[]
}

/** The 13F picture for one symbol, summed across every filer. Position
 * counts come only from the summed source; with the top-ten fallback they
 * are absent, never estimated. */
export interface InstitutionalPositions {
  increased?: { holders: number | null; shares: number | null }
  decreased?: { holders: number | null; shares: number | null }
  held?: { holders: number | null; shares: number | null }
  new?: { holders: number | null; shares: number | null }
  sold_out?: { holders: number | null; shares: number | null }
}
export interface InstitutionalHolder {
  name: string
  date: string | null
  shares: number | null
  change: number | null
  change_pct: number | null
  value: number | null
}
export interface InstitutionalHoldings {
  symbol: string
  source: string | null
  as_of: string | null
  summary: {
    institutional_pct?: number | null
    shares_outstanding?: number | null
    total_value?: number | null
    holders?: number | null
    shares?: number | null
    positions?: InstitutionalPositions
  }
  holders: InstitutionalHolder[]
  total_holders: number | null
}

/** One company's comparison record — ingest/compare. Ratios the vendor states
 * as fractions (a 17.44% margin is 0.1744) arrive as fractions. */
export interface CompareRow {
  symbol: string
  name: string | null
  sector: string | null
  industry: string | null
  market_cap: number | null
  enterprise_value: number | null
  pe: number | null; forward_pe: number | null; peg: number | null
  ps: number | null; pb: number | null; ev_sales: number | null; ev_ebitda: number | null
  dividend_yield: number | null; payout_ratio: number | null
  gross_margin: number | null; operating_margin: number | null; ebitda_margin: number | null; net_margin: number | null
  roe: number | null; roa: number | null
  revenue_growth: number | null; earnings_growth: number | null; earnings_q_growth: number | null
  revenue: number | null; ebitda: number | null; eps: number | null; forward_eps: number | null
  current_ratio: number | null; quick_ratio: number | null; debt_to_equity: number | null
  total_cash: number | null; total_debt: number | null; free_cash_flow: number | null; operating_cash_flow: number | null
  beta: number | null; short_pct_float: number | null; short_ratio: number | null
  avg_volume: number | null; employees: number | null
}
export interface CompareMetrics { rows: CompareRow[]; missing: string[] }
export interface Peers { symbol: string; peers: string[]; source: string | null }

/** Movers by category — ingest/movers. One shape for nine categories. */
export type MoverCategory = "stocks" | "crypto" | "etfs" | "options" | "indices" | "bonds" | "currencies" | "commodities"
export interface CategoryMoverRow {
  symbol: string
  /** Option contracts only: where a click opens the chain. */
  underlying?: string | null
  expiry?: string | null
  /** What the row shows: the plain coin ticker, a contract in words, the symbol otherwise. */
  display: string
  name: string | null
  price: number | null
  change_pct: number | null
  /** A past session's row measured through a corporate action (spin-off, dividend):
   * change_pct is what a holder made, this is the price chart's own move. */
  price_change_pct?: number | null
  corporate_action?: boolean
  /** What the vendor's corporate-actions feed called it ("spin-off", "name change"…). */
  corporate_action_type?: string | null
  /** A spin-off measured as a holder's move: the new company and how many of
   * its shares each parent share received. */
  spin_off?: { new_symbol: string; shares_per_share: number; new_close: number } | null
  /** No source names an event, but the day looks like one: volume this many
   * times its twenty-session average and the new price held the next session. */
  possible_corporate_event?: boolean
  volume_multiple?: number | null
  volume: number
  /** Annualised realised volatility over the last twenty sessions, percent. */
  volatility: number | null
  /** Average dollar volume a day over the last twenty sessions (a coin's 24h dollar volume). */
  liquidity: number | null
  /** Dollars traded today: price × volume, or the vendor's own figure (an
   * option's premium; the dollar-volume tab's volume × volume-weighted price). */
  turnover?: number | null
  /** The price was struck outside the regular session; the change is measured
   * from the last close and the volume beside it is that closed session's. */
  extended?: boolean
  /** The closed session's own move, percent — what the row showed before the
   * bell, kept beside the extended-hours figure. */
  regular_pct?: number | null
  /** When the extended-hours price was struck, New York time. */
  extended_at?: string | null
  /** A commodity fund's kind: precious metals, energy, agriculture… (2026-11-23). */
  group?: string | null
  /** "utc_day": a token's change since its 00:00 UTC daily close, not the
   * last 4pm close the funds beside it measure from; it is on All only. */
  change_basis?: "utc_day" | null
  spark: number[]
}
/** One fund on the Sectors page (/api/sectors). Returns are percent. */
export interface SectorRow {
  symbol: string
  label: string
  name: string | null
  price: number | null
  change_pct: number | null
  w1: number | null; m1: number | null; m3: number | null; ytd: number | null; y1: number | null
  high_52w: number | null
  low_52w: number | null
  /** Dollars traded today: price × volume. */
  turnover: number | null
  /** Return minus SPY's over the same month / three months, in points. */
  rel_m1?: number | null
  rel_m3?: number | null
  rotation?: "leading" | "weakening" | "lagging" | "improving" | null
  /** The closes the returns run from (d1 is the previous close), so live
   * prices can move every return. */
  bases?: { d1?: number | null; w1?: number | null; m1?: number | null; m3?: number | null; ytd?: number | null; y1?: number | null }
}
export interface Sectors {
  benchmark: SectorRow
  sectors: SectorRow[]
  industries: SectorRow[]
  /** Each sector fund's share of the S&P 500, percent; null without a vendor that carries it. */
  weights: Record<string, number> | null
  as_of: string
  source: string | null
}
export interface SectorLeader {
  symbol: string; name: string | null; industry: string | null
  market_cap: number | null; price: number | null; change_pct: number | null
  /** Market value added (negative: lost) today, dollars. */
  value_change: number | null
}
/** /api/sectors/breadth: per sector fund. */
export interface SectorBreadth {
  groups: Record<string, { up: number; down: number; flat: number; companies: number; leaders: SectorLeader[]; drivers: SectorLeader[] }>
  min_market_cap: number
  /** Which companies are counted, in words: "S&P 500 companies", or "US companies over $2B". */
  universe: string
  /** The trading day the changes come from, and whether it is today. */
  session: string | null
  session_is_today: boolean
  as_of: string
}
/** How far back a movers list measures its change: one session, a week (5
 * sessions), a month (21), 3 or 6 months (63, 126), a year (252), the year
 * so far, or the reader's own dates (CUSTOM, with `from` and optionally
 * `to`). Stocks and ETFs only past one session. */
export type MoverPeriod = "1D" | "1W" | "1M" | "3M" | "6M" | "YTD" | "1Y" | "CUSTOM"
export interface CategoryMovers {
  /** Set on a 1W / 1M list: the latest price against the close of
   * `period_from`, both split-adjusted, one point-to-point change. */
  period?: MoverPeriod
  period_label?: string
  period_from?: string
  period_to?: string
  /** How many sessions lie between `period_from` and `period_to`. */
  sessions?: number | null
  /** True while `period_to` is a session still trading. */
  live?: boolean
  /** Set when this list is a PAST session rather than now. */
  session?: string
  previous_session?: string | null
  historical?: boolean
  /** True when the day asked for was not a trading session. */
  closed?: boolean
  /** True when the vendor was ASKED and refused — a different thing from a
   * closed market, and from having no key for it. */
  unavailable?: boolean
  rate_limited?: boolean
  /** A past day of a category that exists only as recorded (options) and was not. */
  not_recorded?: boolean
  category: MoverCategory
  label: string
  change_label: string
  source: string | null
  /** The floors in words, when any apply ("≥ $5 · ≥ $1M turnover"). */
  note: string | null
  /** The floors in force and the category's defaults, so the tile can offer a reset. */
  floors: { min_price: number; min_turnover: number; min_liquidity: number; min_volatility: number; default_min_price: number; default_min_turnover: number }
  as_of: string
  /** The lists are still filling in (the market-wide liquid set is being
   * built for the first time); ask again in a few seconds. */
  filling?: boolean
  /** "venue": liquidity counts only the vendor's own exchange (Alpaca's
   * crypto), not the whole market. */
  liquidity_scope?: "venue"
  /** False when the vendor that answered is a SCRAPED source — read off a
   * public page rather than delivered under a key. The tile says so. */
  official?: boolean
  /** The prices were struck outside the regular session, so the change is
   * measured from the last close while the volume beside it is that closed
   * session's. */
  extended?: boolean
  /** Which session those prices belong to: "Pre-market", "After hours",
   * "Overnight" or "Weekend"; null inside the regular session. */
  session_label?: string | null
  tabs: { id: string; label: string; rows: CategoryMoverRow[] }[]
}

export interface FilingCitation {
  quote: string
}


/** One pre-fetched data section — the ground truth a citation resolves
 * against, not the model's own claim about what it read. */
export interface ResearchSection {
  title: string
  data: unknown
}

export interface ResearchCitation {
  section: number
  title: string
  claim: string
}


/** A declarative external tile — descriptor served by a configured widget
 * backend, validated and cleaned server-side (alphadesk/extwidgets.py). The
 * frontend renders exactly these fields with the house primitives; there is
 * no remote markup or code anywhere in this path. */
export interface ExternalWidgetDef {
  uid: string
  type: "table" | "metrics"
  title: string
  subtitle: string
  params: string[]
  refresh_s: number
  span: number
  columns: { key: string; label: string; align: "left" | "right" }[]
}

export interface ExternalWidgetData {
  uid: string
  type: "table" | "metrics"
  rows?: Record<string, string | number | null>[]
  metrics?: { label: string; value: string | number | null }[]
}

export interface AuthMe {
  auth_required: boolean
  /** The instance is guarded by one shared access token, not accounts: the
   * login screen asks for it alone. */
  token_login?: boolean
  /** `sign_ins`: the methods this account has signed in with, latest
   * first — recorded from 2026-09-18 (2026-09-18). */
  user: {
    email: string
    sign_ins?: { method: string; first_at: string | null; last_at: string | null }[]
  } | null
  /** Where a signed-in reader must go first: the agent-app consent page they
   * left to sign in. Given once. */
  next?: string | null
}

export interface ServerView {
  view_id: string
  name: string
  layout: string
  /** The arrangement the reader named as this view's default; empty until
   * one is named (2026-09-29). */
  baseline?: string
  position: number
}

export interface InsiderTrade {
  transaction_date: string
  filing_date: string
  owner_name: string
  owner_title: string | null
  officer: boolean
  director: boolean
  transaction_type: string
  acquisition_or_disposition: string
  securities_transacted: number | null
  transaction_price: number | null
  transaction_value: number | null
  transaction_code?: string
  plan_10b5_1?: boolean | null
  plan_basis?: "sec_checkbox" | "footnote" | "ai_footnote" | "discretionary" | "compensation" | null
  footnote?: string | null
  filing_url: string
}

export interface TranscriptTakeaways {
  symbol: string
  id: string
  title?: string | null
  date?: string | null
  url?: string | null
  model: string
  cached?: boolean
  plain_english: string
  guidance: { item: string; quote: string }[]
  drivers: { item: string; quote: string }[]
  risks: { item: string; quote: string }[]
  qa_highlights: { item: string; quote: string }[]
}

export interface DocumentQAPayload {
  kind: "news" | "filing" | "transcript"
  question: string
  article_id?: string
  url?: string
  symbol?: string
  id?: string
  form?: string
  company?: string
  history?: { q: string; a: string }[]
}

export interface DocumentQAAnswer {
  kind: string
  question: string
  answer: string
  quotes: string[]
  model: string
}

export interface RadarRow {
  symbol: string
  name?: string | null
  category: "stocks" | "etfs" | "crypto" | "currencies" | "commodities"
  kind: "halt" | "gainer" | "loser"
  halted: boolean
  halt_code?: string | null
  halt_reason?: string | null
  halt_time?: string | null
  resume_time?: string | null
  price?: number | null
  change_pct?: number | null
  liquidity?: number | null
  volatility?: number | null
  latest_news?: {
    article_id: string
    title: string
    source: string
    url: string
    published_at: string
  } | null
  latest_filing?: {
    form: string
    filed_at: string
    url: string
    accession: string
    items: string[]
    item_label?: string | null
  } | null
  brief?: MoverBrief | null
  catalyst_tag?: "halt" | "dilution" | "catalyst" | "filing" | "no_news" | null
  dilution_flag?: DilutionFlag | null
}

export interface RadarSnapshot {
  updated_at: string
  halts_available: boolean
  categories: string[]
  counts: { total: number; halts: number; gainers: number; losers: number }
  rows: RadarRow[]
  auto_brief?: { enabled: boolean; queued: number; recent_hour: number; cap_per_hour: number }
}

export interface BreakingCatalystRow {
  id: string
  symbol: string
  name?: string | null
  event_kind: "filing" | "wire" | "halt"
  tag: string
  dilution: boolean
  title: string
  source: string
  url: string
  at: string
  form?: string | null
  halt_code?: string | null
  halt_reason?: string | null
  price?: number | null
  change_pct?: number | null
  volume?: number | null
  early_move: boolean
  brief?: MoverBrief | null
}

export interface BreakingCatalystsSnapshot {
  updated_at: string
  halts_available: boolean
  counts: { total: number; early: number; filings: number; wire: number; halts: number; dilution: number }
  rows: BreakingCatalystRow[]
  auto_brief?: { enabled: boolean; queued: number; recent_hour: number; cap_per_hour: number }
}

export interface CompanyBriefSource {
  id: string
  kind: string
  label: string
  title: string
  url: string
  at: string
}

export interface CompanyBrief {
  symbol: string
  overview: string
  what_changed: { text: string; source_ids: string[] }[]
  bull_drivers: { text: string; source_ids: string[] }[]
  bear_drivers: { text: string; source_ids: string[] }[]
  sources: CompanyBriefSource[]
  source_counts: { news: number; filings: number; insiders: number }
  model?: string
  cached?: boolean
}

export interface EarningsPreBriefImpliedMove {
  expiry: string
  strike: number
  straddle: number
  spot: number
  implied_move_pct: number
  low_price: number
  high_price: number
}

export interface EarningsPreBrief {
  symbol: string
  report_date: string | null
  session: string | null
  consensus: { eps: number | null; revenue: number | null; analysts: number | null }
  implied_move: EarningsPreBriefImpliedMove | null
  setup_summary: string
  prior_guidance: {
    summary: string
    quote: string
    source_id: string
    filing_url: string
    filing_label: string
  } | null
  watchpoints: { topic: string; detail: string; source_ids: string[] }[]
  risks: { text: string; source_ids: string[] }[]
  sources: CompanyBriefSource[]
  model?: string
  cached?: boolean
}

export interface BoardBrief {
  symbols: string[]
  headline: string
  overview: string
  by_symbol: {
    symbol: string
    price: number | null
    change_pct: number | null
    status: "Catalyst" | "Filing" | "Mover" | "Quiet"
    detail: string
    source_ids: string[]
  }[]
  sources: CompanyBriefSource[]
  source_counts: { symbols: number; news: number; filings: number; insiders: number }
  updated_at: string
  model?: string
  cached?: boolean
}

export interface OptionsExplain {
  symbol: string
  expiry: string
  stats: {
    expiry: string
    spot: number | null
    call_volume: number
    put_volume: number
    pc_volume_ratio: number | null
    call_oi: number
    put_oi: number
    pc_oi_ratio: number | null
    call_wall: { strike: number; oi: number } | null
    put_wall: { strike: number; oi: number } | null
    atm_iv_pct: number | null
    realized_vol_20d_pct: number | null
    implied_move: EarningsPreBriefImpliedMove | null
  }
  summary: string
  bullets: { topic: string; detail: string; source_ids: string[] }[]
  caveat: string
  sources: CompanyBriefSource[]
  model?: string
  cached?: boolean
}

export interface ProfilePlainEnglish {
  symbol: string
  filing_label: string
  filing_url: string
  accession: string
  one_liner: string
  how_it_makes_money: string
  segments: { name: string; detail: string }[]
  key_risks: { risk: string; detail: string }[]
  quote: string
  model?: string
  cached?: boolean
}

export interface NewsDigest {
  label: string
  article_count: number
  overview: string
  themes: { theme: string; detail: string; tickers: string[]; source_ids: string[] }[]
  sources: CompanyBriefSource[]
  model?: string
  cached?: boolean
}

export interface EarningsReactionBrief {
  symbol: string
  report_date: string | null
  move_pct: number | null
  headline: string
  summary: string
  results_vs_expectations: {
    eps_verdict: "Beat" | "Missed" | "In line" | "Uncompared"
    revenue_verdict: "Beat" | "Missed" | "In line" | "Uncompared"
    detail: string
  }
  guidance: {
    direction: "Raised" | "Cut" | "Maintained" | "Not given"
    summary: string
    quote: string
    filing_url: string
    filing_label: string
  }
  drivers: { topic: string; detail: string; source_ids: string[] }[]
  why_moved: string
  sources: CompanyBriefSource[]
  model?: string
  cached?: boolean
}

export interface WeekAheadBrief {
  start: string
  end: string
  headline: string
  overview: string
  events: {
    when: string
    category: "Macro" | "Rates" | "Earnings" | "Corporate"
    title: string
    why_it_matters: string
    source_ids: string[]
  }[]
  sources: CompanyBriefSource[]
  counts: { economic: number; earnings: number; ipos: number; splits: number }
  model?: string
  cached?: boolean
}

export interface AiAuditIssue {
  severity: "high" | "medium" | "low"
  category: string
  detail: string
  source?: string
}

export interface AiAuditRow {
  id: string
  created_at: string
  kind: string
  symbol: string
  writer_model: string
  auditor_model: string
  verdict: "pass" | "warn" | "fail"
  issue_count: number
  issues: AiAuditIssue[]
  summary_snippet: string
}

export interface AiAuditLog {
  counts: { pass: number; warn: number; fail: number; total: number }
  rows: AiAuditRow[]
}

export interface AskDeskAnswer {
  answer: string
  symbols: string[]
  intents: string[]
  sources: CompanyBriefSource[]
  followups: string[]
  model?: string
  elapsed_ms?: number
}

export interface MarketPulse {
  headline: string
  overview: string
  bullets: { text: string; source_ids: string[] }[]
  leading_sectors: { symbol: string; label: string; change_pct: number }[]
  lagging_sectors: { symbol: string; label: string; change_pct: number }[]
  sources: CompanyBriefSource[]
  updated_at: string
  model?: string
  cached?: boolean
}

export interface OwnershipInfo {
  symbol: string
  breakdown?: Record<string, unknown>
  top_holders?: { holder: string | null; shares: number | null; value: number | null;
                  pct_change: number | null; date_reported: string | null }[]
}

export type KeySeam = "news" | "prices" | "transcripts"

export interface UserKeyRow {
  seam: KeySeam
  provider: string
  key_hint: string
  created_at: string
  last_used_at: string | null
  /** News feeds only: stories this feed delivered into the window in the
   * last 24 hours (a story two feeds delivered counts for both). */
  stories_24h?: number
  /** News feeds only: over a held real-time socket, or on the poll. */
  delivery?: "stream" | "poll"
  /** Why this feed last failed (a rejected key, usually), or null when it is working. */
  problem?: string | null
  /** True for a keyless scraped news source or the linked-page switch. */
  scraped?: boolean
}

/** One keyless scraped news switch returned by /api/keys (2026-12-11). */
export interface NewsSourceRow {
  provider: string
  label: string
  note: string
  on: boolean
  /** False for the linked-page reader, which is not a feed. */
  feed: boolean
  stories_24h?: number | null
  problem?: string | null
  every_minutes?: number | null
}

/** A token a reader issued so their own agent can call AlphaDesk's tools. */
export interface AgentAccessToken {
  token_id: string
  name: string
  hint: string
  created_at: string
  last_used_at: string | null
  /** Addresses or ranges the token may be used from; empty means anywhere. */
  allowed_ips: string[]
}


/** What the company FILED for its newest quarter, from SEC EDGAR's XBRL —
 * keyless, so a reader with no vendor still gets it. There is no verdict here
 * and none should be added: the figures and their direction are the answer
 * (invariant 1), and the market's own is the price reaction on the row. */
export type FiledMetric = {
  id: string
  label: string
  unit: "currency" | "percent" | string
  value?: number | null
  prior?: number | null
  /** Percent change. Null through a sign change, where a percent of a negative
   * base reads as a collapse — `direction` still says which way it went. */
  change_pct?: number | null
  /** Margins move in percentage POINTS: 2% -> 4% is +2pp, never "+100%". */
  change_pp?: number | null
  direction?: "up" | "down" | "flat" | null
  /** False for margins, which are arithmetic on two filed figures rather than
   * filed figures themselves. */
  filed?: boolean
}

export type FiledQuarter = {
  symbol: string
  source: string
  period_end?: string | null
  prior_end?: string | null
  /** False when the quarter behind this report is not on file yet — XBRL
   * arrives with the 10-Q/10-K, which can trail the 8-K by weeks. */
  /** "quarterly", or "annual" for a foreign private issuer that files a 20-F
   * and no quarters. A year is not a quarter and the panel must say which. */
  period?: "quarterly" | "half" | "annual"
  /** The currency the company REPORTS in, read off its own filings — DKK for
   * Novo Nordisk, CNY for Alibaba, VND for VinFast. It travels with the
   * figures because without it they are a lie. */
  currency?: string
  covers_report?: boolean | null
  lag_days?: number | null
  note?: string | null
  metrics: FiledMetric[]
}


export const api = {
  authMe: () => get<AuthMe>("/api/auth/me"),
  saveBoard: (symbols: string[], active: string) => put<{ ok: boolean }>("/api/board", { symbols, active }),
  /** The strip this account last had, from whichever browser arranged it. */
  getBoard: () => get<{ symbols: string[]; active: string; updated_at: string | null }>("/api/board"),
  /** Every board this account has arranged, as {page key: tiles}. */
  getLayouts: () =>
    get<{ layouts: Record<string, { tiles: string; updated_at: string | null }> }>("/api/layouts"),
  /** Keep one page's layout; an empty string forgets it. */
  saveLayout: (page: string, tiles: string) =>
    put<{ ok: boolean }>(`/api/layouts/${encodeURIComponent(page)}`, { tiles }),
  agentAccessTokens: () => get<{ url: string; tokens: AgentAccessToken[] }>("/api/agent/access-tokens"),
  issueAgentAccessToken: (name: string, allowedIps: string[] = []) =>
    post<AgentAccessToken & { token: string; url: string }>("/api/agent/access-tokens", { name, allowed_ips: allowedIps }),
  agentConnections: () =>
    get<{ connections: { grant_id: string; client_name: string; created_at: string; last_used_at: string | null }[] }>(
      "/api/agent/connections"),
  revokeAgentConnection: (id: string) =>
    del<{ ok: boolean }>(`/api/agent/connections/${encodeURIComponent(id)}`),
  revokeAgentAccessToken: (id: string) =>
    del<{ ok: boolean }>(`/api/agent/access-tokens/${encodeURIComponent(id)}`),
  keys: () => get<{
    vault: boolean
    /** True when this instance sets keys and sources in the server's settings
     * and refuses every change here (2026-12-12). */
    locked?: boolean
    /** True when ALPHADESK_AI_API_KEY is configured for on-demand reader tools (2026-12-13). */
    ai_enabled?: boolean
    keys: UserKeyRow[]
    /** Feeds with stories still in the store that you no longer have a key
     * for — they age out at `news_keep_days`. Named so a publisher in the
     * news list is never unaccountable. */
    orphan_feeds?: { provider: string; stories: number }[]
    /** Keyless scraped news sources and the linked-page switch (2026-12-11). */
    news_sources?: NewsSourceRow[]
    /** How many symbols the scraped watch list currently holds (board, movers, halts). */
    news_watching?: number
    news_keep_days?: number
    news_poll_minutes?: number
  }>("/api/keys"),
  views: () => get<{ views: ServerView[] }>("/api/views"),
  setView: (id: string, body: { name: string; layout: string; position?: number; baseline?: string }) =>
    put<{ ok: boolean }>(`/api/views/${id}`, body),
  deleteView: (id: string) => del<{ ok: boolean }>(`/api/views/${id}`),
  saveBasket: (id: string, body: { label: string; why: string; symbols: string }) =>
    put<{ ok: boolean; id: string; symbols: string[] }>(`/api/baskets/${encodeURIComponent(id)}`, body),
  deleteBasket: (id: string) => del<{ ok: boolean }>(`/api/baskets/${encodeURIComponent(id)}`),
  dataVendors: () => get<DataVendors>("/api/data/vendors"),
  catalysts: (limit = 60) => get<CatalystFeed>(`/api/catalysts?limit=${limit}`),
  // `unavailable` names a source that IS switched on and could not be read,
  // per source (2026-09-23). It is not a 428: there is no key to connect, so
  // the panel must print what happened instead of a key prompt.
  halts: (limit = 60) =>
    get<{ halts: HaltRow[] | null; unavailable?: Record<string, string> }>(`/api/halts?limit=${limit}`),
  socialPosts: (limit = 20) =>
    get<{ posts: SocialPost[]; unavailable?: Record<string, string> }>(`/api/social/posts?limit=${limit}`),
  /** Read a scraped source NOW and report what happened — the reader's ask,
   * never a page load, because it reaches a third-party site. */
  checkSource: (name: string) =>
    post<{ source: string; ok: boolean; rows?: number; reason: string | null; took_ms: number }>(
      `/api/sources/${encodeURIComponent(name)}/check`, {}),
  filingFeed: (limit = 40) => get<FilingFeed>(`/api/filings/feed?limit=${limit}`),
  govFeed: (limit = 40, days = 7) => get<GovFeed>(`/api/gov/feed?limit=${limit}&days=${days}`),
  /** Switch a scraped source on. There is no key, so this is the whole of
   * connecting one; switching off is the ordinary key removal. */
  enableSource: (name: string) =>
    put<{ ok: boolean }>(`/api/sources/${encodeURIComponent(name)}`, {}),
  setKey: (seam: KeySeam, body: { provider: string; api_key: string; api_secret?: string; base_url?: string; model?: string }) =>
    put<{ ok: boolean; key_hint: string }>(`/api/keys/${seam}`, body),
  /** The reader's vendor keys as a file sealed under a passphrase they chose
   * (2026-10-02). The one place a key leaves the vault, so it asks for a fresh
   * sign-in: ReauthRequired says to sign in again, any other failure is a message. */
  exportKeys: async (passphrase = ""): Promise<{ blob: Blob; name: string }> => {
    const r = await fetch("/api/keys/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ passphrase }),
    })
    if (!r.ok) {
      noteUnauthorized("/api/keys/export", r.status)
      const detail = await r.json().catch(() => null)
      if (r.status === 403 && detail?.reauth) throw new ReauthRequired(detail.detail)
      throw new Error(detail?.detail ?? `${r.status} ${r.statusText}`)
    }
    return { blob: await r.blob(), name: downloadName(r.headers.get("Content-Disposition")) }
  },
  useMarketDataKeyForNews: () => post<{ ok: boolean }>("/api/keys/news/alpaca/use-market-data", {}),
  deleteKey: (seam: KeySeam, provider?: string) =>
    del<{ ok: boolean }>(provider
      ? `/api/keys/${seam}/${encodeURIComponent(provider)}`
      : `/api/keys/${seam}`),
  tokenLogin: (token: string) =>
    post<{ user: { email: string } }>("/api/auth/token-login", { token }),
  login: (email: string, password: string) =>
    post<{ user: { email: string } }>("/api/auth/login", { email, password }),
  logout: () => post<{ ok: boolean }>("/api/auth/logout", {}),
  logoutAll: () => post<{ ok: boolean }>("/api/auth/logout-all", {}),
  externalWidgets: () =>
    get<{ widgets: ExternalWidgetDef[] }>("/api/widgets/external"),
  externalWidgetData: (uid: string, symbol?: string) =>
    get<ExternalWidgetData>(
      `/api/widgets/external/data?uid=${encodeURIComponent(uid)}` +
      (symbol ? `&symbol=${encodeURIComponent(symbol)}` : "")),
  filings: (symbol: string) =>
    get<{ symbol: string; filings: FilingRow[] }>(`/api/filings/${encodeURIComponent(symbol)}`),
  /** The reader opening a calendar row is the ask. */
  chart: (symbol: string, days = 2) =>
    get<ChartSeries>(`/api/chart/${encodeURIComponent(symbol)}?days=${days}`),
  company: (symbol: string) => get<CompanyProfile>(`/api/company/${encodeURIComponent(symbol)}`),
  /** The active price provider's interval catalogue — what the toolbar
   * offers, fine to coarse, with how far back each reaches. */
  chartCapabilities: () => get<ChartCapabilities>("/api/chart/capabilities"),
  chartRange: (symbol: string, range: ChartRange, interval?: string, before?: string, source?: string,
               need?: number) =>
    get<ChartSeries>(
      `/api/chart/${encodeURIComponent(symbol)}?range=${range}` +
      (interval ? `&interval=${interval}` : "") +
      // A HISTORY PAGE: the bars before this instant, one range-span deep,
      // from the SOURCE the first page came from — never the other tape.
      (before ? `&before=${encodeURIComponent(before)}` : "") +
      (source ? `&source=${source}` : "") +
      // How many bars of BLANK the view has to the left of the oldest one.
      // The server reaches further back until one page covers it, so a
      // zoomed-out chart fills in a step rather than creeping.
      (before && need ? `&need=${Math.round(need)}` : "")),
  news: () => get<{ articles: NewsArticle[] }>("/api/news"),
  /** One story with its full text where the reader's feed delivers it, or
   * read from the linked page when switched on. Query form carries IDs that
   * include slashes or colons (FMP URLs, TradingView IDs). */
  newsStory: (id: string) => get<NewsArticle>(`/api/news/story?id=${encodeURIComponent(id)}`),
  newsExplain: (articleId: string) =>
    post<NewsExplain>("/api/news/explain", { article_id: articleId }),
  filingExplain: (body: { url: string; form?: string; company?: string; accession?: string }) =>
    post<FilingExplain>("/api/filings/explain", body),
  whyMovingCached: (symbol: string) =>
    get<{ brief: MoverBrief | null }>(`/api/symbol/${encodeURIComponent(symbol)}/why-moving`),
  whyMoving: (symbol: string, ctx?: { kind?: string; change_pct?: number | null; halt_code?: string | null; halt_reason?: string | null }) =>
    post<MoverBrief>(`/api/symbol/${encodeURIComponent(symbol)}/why-moving`, ctx ?? {}),
  transcriptTakeaways: (symbol: string, id: string) =>
    post<TranscriptTakeaways>(`/api/transcripts/${encodeURIComponent(symbol)}/takeaways`, { id }),
  askDocument: (body: DocumentQAPayload) =>
    post<DocumentQAAnswer>("/api/ai/ask-document", body),
  askDesk: (body: {
    question: string
    symbol?: string | null
    board?: string[]
    page?: string
    history?: { role: "user" | "assistant"; content: string }[]
    deep?: boolean
  }) => post<AskDeskAnswer>("/api/ai/ask", body),
  aiAuditLog: (opts?: { verdict?: string; limit?: number }) => {
    const p = new URLSearchParams()
    if (opts?.verdict) p.set("verdict", opts.verdict)
    if (opts?.limit) p.set("limit", String(opts.limit))
    const qs = p.toString()
    return get<AiAuditLog>(`/api/ai/audit${qs ? `?${qs}` : ""}`)
  },
  radar: (top = 20) => get<RadarSnapshot>(`/api/radar?top=${top}`),
  breakingCatalysts: (limit = 80) => get<BreakingCatalystsSnapshot>(`/api/catalysts/breaking?limit=${limit}`),
  companyBriefCached: (symbol: string) =>
    get<{ brief: CompanyBrief | null }>(`/api/symbol/${encodeURIComponent(symbol)}/company-brief`),
  companyBriefGenerate: (symbol: string, force = false) =>
    post<CompanyBrief>(`/api/symbol/${encodeURIComponent(symbol)}/company-brief${force ? "?force=true" : ""}`, {}),
  marketPulseCached: () => get<{ pulse: MarketPulse | null }>("/api/market/pulse"),
  marketPulseGenerate: (force = false) =>
    post<MarketPulse>(`/api/market/pulse${force ? "?force=true" : ""}`, {}),
  earningsPreBriefCached: (symbol: string) =>
    get<{ brief: EarningsPreBrief | null }>(`/api/earnings/pre-brief/${encodeURIComponent(symbol)}`),
  earningsPreBriefGenerate: (
    symbol: string,
    opts?: {
      report_date?: string | null
      session?: string | null
      eps_estimate?: number | null
      revenue_estimate?: number | null
      force?: boolean
    },
  ) =>
    post<EarningsPreBrief>(
      `/api/earnings/pre-brief/${encodeURIComponent(symbol)}${opts?.force ? "?force=true" : ""}`,
      {
        report_date: opts?.report_date ?? null,
        session: opts?.session ?? null,
        eps_estimate: opts?.eps_estimate ?? null,
        revenue_estimate: opts?.revenue_estimate ?? null,
        force: Boolean(opts?.force),
      },
    ),
  boardBriefCached: (symbols: string[]) =>
    get<{ brief: BoardBrief | null }>(`/api/portfolio/brief?symbols=${encodeURIComponent(symbols.join(","))}`),
  boardBriefGenerate: (symbols: string[], force = false) =>
    post<BoardBrief>(`/api/portfolio/brief${force ? "?force=true" : ""}`, { symbols, force }),
  optionsExplainCached: (symbol: string, expiry?: string | null) =>
    get<{ brief: OptionsExplain | null }>(
      `/api/options/${encodeURIComponent(symbol)}/explain${expiry ? `?expiry=${encodeURIComponent(expiry)}` : ""}`,
    ),
  optionsExplainGenerate: (symbol: string, expiry?: string | null, force = false) =>
    post<OptionsExplain>(
      `/api/options/${encodeURIComponent(symbol)}/explain${force ? "?force=true" : ""}`,
      { expiry: expiry ?? null, force },
    ),
  profilePlainEnglishCached: (symbol: string) =>
    get<{ brief: ProfilePlainEnglish | null }>(`/api/company/${encodeURIComponent(symbol)}/plain-english`),
  profilePlainEnglishGenerate: (symbol: string, force = false) =>
    post<ProfilePlainEnglish>(`/api/company/${encodeURIComponent(symbol)}/plain-english${force ? "?force=true" : ""}`, {}),
  newsDigest: (
    articles: { article_id?: string; title: string; source?: string | null; published_at?: string | null; summary?: string | null; url?: string | null; tickers?: string[] }[],
    label = "Market news",
    force = false,
  ) =>
    post<NewsDigest>("/api/news/digest", { articles, label, force }),
  earningsReactionCached: (symbol: string) =>
    get<{ brief: EarningsReactionBrief | null }>(`/api/earnings/reaction/${encodeURIComponent(symbol)}`),
  earningsReactionGenerate: (
    symbol: string,
    opts?: {
      report_date?: string | null
      move_pct?: number | null
      eps_estimate?: number | null
      revenue_estimate?: number | null
      force?: boolean
    },
  ) =>
    post<EarningsReactionBrief>(
      `/api/earnings/reaction/${encodeURIComponent(symbol)}${opts?.force ? "?force=true" : ""}`,
      {
        report_date: opts?.report_date ?? null,
        move_pct: opts?.move_pct ?? null,
        eps_estimate: opts?.eps_estimate ?? null,
        revenue_estimate: opts?.revenue_estimate ?? null,
        force: Boolean(opts?.force),
      },
    ),
  weekAheadCached: (start?: string | null) =>
    get<{ brief: WeekAheadBrief | null }>(`/api/calendars/week-ahead${start ? `?start=${encodeURIComponent(start)}` : ""}`),
  weekAheadGenerate: (start?: string | null, force = false) =>
    post<WeekAheadBrief>(`/api/calendars/week-ahead${force ? "?force=true" : ""}`, { start: start ?? null, force }),
  /** Older stories (published before `before`), or a search of everything
   * stored (`q`). */
  newsTerms: (q: string) =>
    get<{ tickers: string[]; names: string[] }>(`/api/news/terms?q=${encodeURIComponent(q)}`),
  /** Window stories related in MEANING to `q` (the self-hosted embedding
   * model, 2026-09-19); empty until the model is ready. */
  newsRelated: (q: string) =>
    get<{ articles: NewsArticle[]; ready: boolean }>(`/api/news/related?q=${encodeURIComponent(q)}`),
  newsPage: (opts: { before?: string; q?: string; limit?: number; symbol?: string }) => {
    const p = new URLSearchParams()
    if (opts.before) p.set("before", opts.before)
    if (opts.q) p.set("q", opts.q)
    if (opts.symbol) p.set("symbol", opts.symbol)
    p.set("limit", String(opts.limit ?? 100))
    return get<{ articles: NewsArticle[] }>(`/api/news?${p.toString()}`)
  },
  system: () => get<SystemInfo>("/api/system"),
  fundamentals: (symbol: string, period: MetricPeriod) =>
    get<Fundamentals>(`/api/fundamentals/${encodeURIComponent(symbol)}?period=${period}`),
  search: (q: string, limit = 50) =>
    get<{ results: SymbolHit[]; trending: boolean }>(
      `/api/search?q=${encodeURIComponent(q)}&limit=${limit}`),
  earningsFind: (symbol: string) =>
    get<EarningsFind>(`/api/earnings/find?symbol=${encodeURIComponent(symbol)}`),
  earningsWeek: (start?: string) =>
    get<EarningsWeek>(`/api/earnings/week${start ? `?start=${start}` : ""}`),
  earningsFiled: (symbol: string, on?: string) =>
    get<FiledQuarter>(`/api/earnings/filed/${encodeURIComponent(symbol)}${on ? `?on=${on}` : ""}`),
  earningsFiledExtract: (symbol: string, on?: string) =>
    post<ExtractedRelease>(`/api/earnings/filed/${encodeURIComponent(symbol)}/extract${on ? `?on=${encodeURIComponent(on)}` : ""}`, {}),
  earningsContext: (symbol: string) =>
    get<EarningsContext>(`/api/earnings/context/${encodeURIComponent(symbol)}`),
  earningsHistory: (symbol: string) =>
    get<EarningsHistory>(`/api/earnings/history/${encodeURIComponent(symbol)}`),
  transcripts: (symbol: string) =>
    get<TranscriptList>(`/api/transcripts/${encodeURIComponent(symbol)}`),
  transcript: (symbol: string, id: string) =>
    get<TranscriptDoc>(`/api/transcripts/${encodeURIComponent(symbol)}/${encodeURIComponent(id)}`),
  earningsInsights: (symbol: string) =>
    get<EarningsInsights>(`/api/earnings/insights/${encodeURIComponent(symbol)}`),
  tape: () => get<{ tape: TapeEntry[] }>("/api/tape"),
  indices: () => get<{ indices: TapeEntry[] }>("/api/indices"),
  themes: () => get<{ themes: Theme[] }>("/api/themes"),
  optionExpirations: (symbol: string) =>
    get<{ symbol: string; expirations: string[] }>(
      `/api/options/${encodeURIComponent(symbol)}`),
  optionChain: (symbol: string, expiry: string) =>
    get<OptionChain>(
      `/api/options/${encodeURIComponent(symbol)}/chain?expiry=${encodeURIComponent(expiry)}`),
  optionFlow: (symbols: string[], minPremium: number) =>
    get<OptionFlow>(`/api/options-flow?symbols=${encodeURIComponent(symbols.join(","))}&min_premium=${minPremium}`),
  /** `fill` asks the server for fields a quote vendor may not carry —
   * "range" for the 52-week high and low, "cap" for market capitalisation.
   * Each costs one request for the whole basket, so only a page that shows
   * those columns asks. */
  quotes: (symbols: string[], fill?: string) =>
    get<{ quotes: Record<string, Quote | null> }>(
      `/api/quotes?symbols=${encodeURIComponent(symbols.join(","))}${fill ? `&fill=${encodeURIComponent(fill)}` : ""}`),
  crypto: (top = 20) => get<CryptoMovers>(`/api/crypto?top=${top}`),
  quote: (symbol: string) => get<Quote>(`/api/quote/${encodeURIComponent(symbol)}`),
  movers: (top = 20) => get<Movers>(`/api/movers?top=${top}`),
  sectors: () => get<Sectors>("/api/sectors"),
  sectorBreadth: () => get<SectorBreadth>("/api/sectors/breadth"),
  categoryMovers: (category: MoverCategory, top = 20, floors?: { min_price: number; min_turnover: number; min_liquidity: number; min_volatility: number } | null, session?: string | null, period?: MoverPeriod,
                   range?: { from: string; to?: string | null } | null) =>
    get<CategoryMovers>(`/api/movers/${category}?top=${top}${floors
      ? `&min_price=${floors.min_price}&min_turnover=${floors.min_turnover}&min_liquidity=${floors.min_liquidity}&min_volatility=${floors.min_volatility}` : ""}${
      session ? `&session=${session}` : ""}${period && period !== "1D" ? `&period=${period}` : ""}${
      period === "CUSTOM" && range ? `&from=${range.from}${range.to ? `&to=${range.to}` : ""}` : ""}`),
  /** The last sessions that actually opened, newest first. A weekend or a
   * holiday is not a session, so the stepper needs the real list rather
   * than stepping back a calendar day at a time. */
  moverSessions: (category: MoverCategory, count = 10) =>
    get<{ sessions: string[] }>(`/api/movers/${category}/sessions?count=${count}`),
  earnings: (days = 7) =>
    get<{ upcoming: EarningsRow[]; reported: EarningsRow[] }>(`/api/earnings?days=${days}`),
  insider: (symbol: string) =>
    get<{ symbol: string; trades: InsiderTrade[] }>(`/api/insider/${encodeURIComponent(symbol)}`),
  ownership: (symbol: string) =>
    get<OwnershipInfo>(`/api/ownership/${encodeURIComponent(symbol)}`),
  compareMetrics: (symbols: string[]) =>
    get<CompareMetrics>(`/api/compare/metrics?symbols=${encodeURIComponent(symbols.join(","))}`),
  peers: (symbol: string) => get<Peers>(`/api/peers/${encodeURIComponent(symbol)}`),
  institutional: (symbol: string, limit = 25) =>
    get<InstitutionalHoldings>(`/api/institutional/${encodeURIComponent(symbol)}?limit=${limit}`),
  corporateActions: (symbol: string) =>
    get<CorporateActions>(`/api/corporate-actions/${encodeURIComponent(symbol)}`),
  analysts: (symbol: string) => get<AnalystView | null>(`/api/analysts/${encodeURIComponent(symbol)}`),
  fund: (symbol: string) => get<FundProfile | null>(`/api/fund/${encodeURIComponent(symbol)}`),
  relatedFunds: (symbol: string) => get<RelatedFunds>(`/api/funds/related/${encodeURIComponent(symbol)}`),
  keyStats: (symbol: string) => get<KeyStats | null>(`/api/stats/${encodeURIComponent(symbol)}`),
  moveState: (symbol: string) => get<MoveState>(`/api/move-state/${encodeURIComponent(symbol)}`),
  economic: (start?: string, end?: string) =>
    get<EconomicCalendar>(`/api/economic?start=${start ?? ""}&end=${end ?? ""}`),
  dividendCalendar: (start: string, end: string) =>
    get<CorporateCalendar<DividendEvent>>(`/api/calendars/dividends?start=${start}&end=${end}`),
  splitCalendar: (start: string, end: string) =>
    get<CorporateCalendar<SplitEvent>>(`/api/calendars/splits?start=${start}&end=${end}`),
  ipoCalendar: (start: string, end: string) =>
    get<CorporateCalendar<IpoEvent>>(`/api/calendars/ipos?start=${start}&end=${end}`),
}

/** Market-wide corporate calendars — ingest/corporate_calendars.py. */
export interface CorporateCalendar<T> {
  start: string; end: string; rows: T[]; source: string | null
  /** The vendors that answered, in catalogue order (splits only). */
  vendors?: string[]
  /** Whether a chart vendor was asked if past listings traded (IPOs only). */
  checked?: boolean
}
export interface DividendEvent {
  symbol: string; company_name: string | null
  ex_date: string; record_date: string | null; payment_date: string | null; declaration_date: string | null
  amount: number | null; adjusted_amount: number | null
  /** Already a percent: 0.8 is 0.8%. */
  yield_pct: number | null
  frequency: string | null
  /** Average daily dollar volume over twenty sessions, from the chart vendor. */
  liquidity: number | null; low_liquidity: boolean | null
  /** Market capitalisation today, from the company data vendor. */
  market_cap?: number | null
}
export interface SplitEvent {
  symbol: string; company_name: string | null; date: string
  /** New shares for old: `to` for every `from` (1 for 20 is a reverse split). */
  to: number | null; from: number | null; reverse: boolean; kind: string | null
  /** The vendors listing it. */
  sources?: string[]
  /** True when two vendors list the same ratio, false when only one of the
   * answering vendors does, null when a single vendor answered. */
  corroborated?: boolean | null
  /** Each vendor's date when they listed it days apart. */
  vendor_dates?: Record<string, string>
}
export interface IpoEvent {
  symbol: string | null; date: string; company: string | null; exchange: string | null; status: string | null
  shares: number | null; price_low: number | null; price_high: number | null; market_cap: number | null
  /** Shares times the middle of the price range, when both are known. */
  deal_size: number | null
  /** Read from the name: a company IPO, a blank-check company or its units,
   * rights and warrants, an ETF or fund, or another company's warrants. */
  kind?: "company" | "blank_check" | "fund" | "other_security"
  /** Once the date has passed, from the reader's chart vendor: it traded from
   * `first_trade`, it was already trading (an uplisting or rename), or it has
   * no trades. Null for a date still ahead or when nothing was checked. */
  listing?: "listed" | "already_trading" | "no_trades" | null
  first_trade?: string | null
}

export interface EconomicEvent {
  /** ISO datetime in UTC, or a bare date when the source gives no time. */
  time: string | null
  country: string | null
  event: string
  impact: "low" | "medium" | "high" | null
  actual: number | null; estimate: number | null; previous: number | null
  unit: string | null
  /** The row is on the AGENCY's own release clock, because the vendor's
   * time disagreed with it; `vendor_time` is what the vendor said. */
  time_source?: "agency" | null
  time_agency?: string | null
  vendor_time?: string | null
}
export interface EconomicCalendar {
  start: string; end: string
  rows: EconomicEvent[]
  /** The vendor that answered, or null with `note` naming the key that would. */
  source: string | null
  note: string | null
}

/** The summary block. Fractions stay fractions (profit_margin 0.276) except
 * dividend_yield, which the vendors already state as a percent. */
/** The latest session's shape and its high (desk/movestate.py). Measurements
 * only: nothing here says the high is in. */
export interface UpDownVolume {
  bars: number
  up_bars: number
  down_bars: number
  up_volume: number
  down_volume: number
  up_to_down_volume: number | null
}
export interface MomentumAtHigh {
  at_high: number
  earlier_peak: number | null
  earlier_peak_at: string | null
  peaked_before_price: boolean | null
}
export interface UsualHighTime {
  reliable: boolean
  sessions: number
  note?: string
  window?: string
  median_high_at?: string
  compared_with?: string
  set_later_than_now?: number
  highs?: { date: string; high_at: string }[]
}
export interface SessionHigh {
  reliable: boolean
  note?: string
  high?: number
  high_at?: string
  minutes_since_high?: number
  down_from_high_pct?: number | null
  at_session_high?: boolean
  new_highs?: { last_30min: number; last_60min: number; session: number }
  vwap?: { session_vwap: number | null; last_vs_vwap_pct: number | null; high_vs_vwap_pct: number | null }
  volume?: { since_high: UpDownVolume; last_30min_into_high: UpDownVolume }
  range?: { session_range_pct: number | null; typical_daily_range_pct: number | null; session_range_in_typical_ranges: number | null }
  momentum?: { reliable: boolean; note?: string; rsi_9?: MomentumAtHigh | null; macd_hist?: MomentumAtHigh | null; rsi_margin_points?: number }
  usual_high_time?: UsualHighTime | null
}
export interface MoveState {
  symbol: string
  session: string | null
  reliable: boolean
  given_back_from_high_pct?: number | null
  prices?: { prev_close: number | null; open: number; high: number; low: number; last: number }
  session_high: SessionHigh
}

export interface KeyStats {
  symbol: string; name: string | null; currency: string | null; quote_type: string | null
  vendor?: string | null
  price: number | null; previous_close: number | null; open: number | null; day_low: number | null; day_high: number | null
  volume: number | null; avg_volume: number | null; avg_volume_10d: number | null
  week52_low: number | null; week52_high: number | null; week52_position: number | null
  avg_50d: number | null; avg_200d: number | null
  market_cap: number | null; enterprise_value: number | null; shares_outstanding: number | null; float_shares: number | null
  beta: number | null; trailing_pe: number | null; forward_pe: number | null; peg: number | null
  price_to_book: number | null; price_to_sales: number | null; ev_to_ebitda: number | null
  trailing_eps: number | null; forward_eps: number | null; book_value: number | null
  dividend_rate: number | null; dividend_yield: number | null; payout_ratio: number | null
  held_insiders: number | null; held_institutions: number | null
  revenue: number | null; profit_margin: number | null; return_on_equity: number | null
  total_cash: number | null; total_debt: number | null; free_cash_flow: number | null
  ex_dividend_date: string | null; earnings_date: string | null; fiscal_year_end: string | null
  /** Present only when this record's figures cannot all be read beside its
   * price — see the note in ingest/keystats.py. `pre_split` figures are TRUE
   * but restated to an older share count; `share_count` ones contradict each
   * other and are withheld. */
  basis?: {
    pre_split: string[]; share_count: string[]
    marked: string[]; withheld: string[]
    split: { date: string | null; to: number; from: number; reverse: boolean; sources: string[] } | null
  } | null
}

/** The sell side on one symbol: the target range, the rating distribution by
 * month (periods: "0m" this month, "-1m" the last…), the recent
 * rating changes, and the twice-monthly short-interest report. */
/** A fund built ON a company: a leveraged or inverse single-stock product,
 * an option-income fund, a buffered one. `kind` and `leverage` are read
 * from the fund's own name, which is all the listing carries. */
export interface RelatedFund {
  symbol: string
  name: string
  kind: "leveraged" | "inverse" | "income" | "buffered" | "paired" | "other"
  leverage: number | null
  matched: "ticker" | "name"
  price: number | null
  change_pct: number | null
  /** Shares traded this session, from the same quote as the price. The
   * panel shows it in dollars, which is what compares across funds. */
  volume: number | null
}

export interface RelatedFunds {
  symbol: string
  company: string | null
  funds: RelatedFund[]
  /** The symbol is itself a fund: nothing is built on it. */
  is_fund: boolean
  source: string | null
}

export interface AnalystView {
  symbol: string
  targets: { current: number | null; low: number | null; mean: number | null; median: number | null; high: number | null; analysts?: number | null
    /** FMP: the targets firms set recently, each firm's latest once — the
     * window (last month, else three months), how many firms, their average,
     * and each firm's figure and day, newest first. */
    recent_window?: "month" | "quarter" | null; recent_count?: number | null
    recent_mean?: number | null; recent_firms?: { firm: string; target: number; date: string }[] }
  /** mean: 1 strong buy … 5 strong sell. */
  recommendation: { mean: number | null; key: string | null; analysts: number | null }
  distribution: { period: string; strong_buy: number; buy: number; hold: number; sell: number; strong_sell: number
    /** The day the vendor recorded that month's count, where it says. */
    as_of?: string | null }[]
  /** Which firms in the rating changes acted in the last `active_days`, newest
   * first, out of how many firms the changes name. */
  rating_activity?: { firms: number; active: string[]; active_days: number }
  changes: {
    date: string | null; firm: string | null; to_grade: string | null; from_grade: string | null
    action: string | null; target_action: string | null; target: number | null; prior_target: number | null
    /** The day the prior target was set — it can be months before the change. */
    prior_target_date?: string | null
  }[]
  short_interest: {
    shares_short: number | null; prior_month: number | null; days_to_cover: number | null
    pct_float: number | null; float_shares: number | null; as_of: string | null
  }
  /** Which of the user's vendors served each section. */
  sources?: Record<string, string>
  /** The key prompt for each section no connected vendor serves. */
  needs?: Partial<Record<"analyst_ratings" | "price_targets" | "rating_changes" | "short_interest", KeyPromptBody>>
}

/** What an ETF or mutual fund holds. Percentages are percents (8.08, not 0.0808). */
export interface FundProfile {
  symbol: string
  vendor?: string | null
  quote_type: string | null
  category: string | null; family: string | null; legal_type: string | null; description: string | null
  expense_ratio: number | null; turnover: number | null; net_assets: number | null
  holdings: { symbol: string | null; name: string | null; weight: number | null }[]
  top_weight: number | null
  sectors: { key: string; label: string; weight: number | null }[]
  assets: { key: string; label: string; weight: number | null }[]
  /** The vendor answered the profile but its plan refuses the holdings list. */
  holdings_needs_key?: KeyPromptBody | null
  /** The vendor the holdings LIST came from, when it is not the one that
   * answered the rest of the fund record (2026-09-18). */
  holdings_vendor?: string | null
  /** When the holdings source last refreshed them, as it states it. */
  as_of?: string | null
}

// The market runs on US Eastern; show all decision timestamps there.
const ET = "America/New_York"

// "YYYY-MM-DD" in ET — used as a stable grouping key.
export function etDateKey(ts: string): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: ET,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(ts))
}

// "Tue 07-21" in ET — a compact day-group header.
export function etDayLabel(ts: string): string {
  const wd = new Intl.DateTimeFormat("en-US", { timeZone: ET, weekday: "short" }).format(
    new Date(ts),
  )
  return `${wd} ${etDateKey(ts).slice(5)}`
}

// Group items by their ET day (newest day first), preserving each item's incoming
// order within a day. `ts` picks the timestamp to group on.
export function groupByDayKey<T>(
  items: T[],
  ts: (x: T) => string,
): { key: string; label: string; items: T[] }[] {
  const map = new Map<string, T[]>()
  for (const it of items) {
    const k = etDateKey(ts(it))
    ;(map.get(k) ?? map.set(k, []).get(k)!).push(it)
  }
  return [...map.entries()]
    .sort((a, b) => (a[0] < b[0] ? 1 : -1))
    .map(([key, group]) => ({ key, label: etDayLabel(ts(group[0])), items: group }))
}

// "Jul 18, 14:23" in ET.
export function etDateTime(ts: string): string {
  return new Intl.DateTimeFormat("en-US", {
    timeZone: ET,
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  }).format(new Date(ts))
}



// ── Dropping a read the reader has walked away from (2026-09-25, #80) ──────
//
// WHY THIS EXISTS. Cycling quickly through pages left every abandoned
// page's requests running: measured on the reader's own machine at up to
// 60 in flight at once, with 55 still going after they had already moved
// on. Those answers arrive for a page nobody is looking at, and each one is
// still parsed and still wakes the data layer.
//
// WHAT IT DOES NOT DO, and this matters when judging whether it helped:
// every endpoint here is a synchronous handler on a fixed pool of server
// workers, and a client that hangs up does NOT stop the handler — it runs
// to completion regardless. So this frees the BROWSER, not the server. If
// the pool is what the reader is really waiting behind, the fix for that
// is a different one and belongs on the server.
//
// HOW. The data layer hands each read an abort signal, and every read in
// this file funnels through one get(). Rather than thread a parameter
// through sixty-eight endpoint functions and sixty-seven call sites, on()
// leaves the signal where the very next get() picks it up:
//
//   queryFn: ({ signal }) => on(signal).keyStats(symbol)
//
// IT IS DELIBERATELY ONE-SHOT, and cleared again on the next microtask.
// An endpoint that awaits something before calling get() would otherwise
// pick up a LATER reader's signal and be cancelled when that unrelated
// panel closed. Clearing it means such a call is simply not cancellable —
// the behaviour we had before — which is the right way for this to fail.
let nextSignal: AbortSignal | undefined

/** Mark the next read as belonging to a panel that may go away. */
export function on(signal?: AbortSignal): typeof api {
  nextSignal = signal
  queueMicrotask(() => { nextSignal = undefined })
  return api
}
