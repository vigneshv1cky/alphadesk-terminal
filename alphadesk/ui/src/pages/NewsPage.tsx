import { useEffect, useMemo, useRef, useState } from "react"
import { QueryFailure } from "@/components/KeyPrompt"
import { useSearchParams } from "react-router-dom"
import { X, Sparkles } from "lucide-react"
import { ComposedBoard } from "@/components/ComposedBoard"
import { HeadlineTickers } from "@/components/HeadlineTickers"
import { NewsDigestBar } from "@/components/NewsDigestBar"
import { NewsFeedStatus } from "@/components/NewsFeedStatus"
import { NewsReader } from "@/components/NewsReader"
import { on, api, type NewsArticle, type NewsDigest } from "@/lib/api"
import { useBoardSymbols } from "@/lib/boardSymbols"
import { boardStories } from "@/lib/newsSeen"
import { useNews, useUserKeys } from "@/lib/queries"
import { vendorLabel } from "@/lib/vendors"
import { storyKind, KIND_LABEL, type StoryKind } from "@/lib/newsKind"
import { Btn, Empty, fieldCls, Widget, btnCls } from "@/components/terminal"
import { newsTime } from "@/lib/newsClock"
import { useWindowedRows } from "@/lib/windowedRows"
import { useReturnScroll } from "@/lib/scrollReturn"
import { groupSimilarStories } from "@/lib/newsDedupe"
import { matchesStory, taggedWith, tickersIn } from "@/lib/newsMatch"
import { useMutation, useQuery } from "@tanstack/react-query"


/** The news view — a reading list beside a reader.
 *
 * Clicking a headline opens the story IN the terminal: the right pane shows
 * what the pipeline actually holds — title, source, time, the provider's
 * summary, the story's tickers, and the enrichment's sentiment/category when
 * it has run — with the original a deliberate click away. Only the summary is
 * ours to show; the full body belongs to the source, so the reader pane says
 * where it ends and links out rather than pretending.
 *
 * Nothing is ranked: newest-first is chronology, and the filter is the
 * reader narrowing their own view. Stories arrive deduped from /api/news —
 * one row per article, however many tickers it names.
 */

/** Below 900px the board is one column, so the Reader panel lands under the
 * whole list — a tapped headline appeared to do nothing. On those widths the
 * story opens IN the list panel with a back row (the market-news tile's
 * pattern) and the separate Reader panel is not rendered at all. */
function useOneColumn(): boolean {
  const [narrow, setNarrow] = useState(() => {
    try { return window.matchMedia("(max-width: 900px)").matches } catch { return false }
  })
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 900px)")
    const on = () => setNarrow(mq.matches)
    mq.addEventListener("change", on)
    return () => mq.removeEventListener("change", on)
  }, [])
  return narrow
}

/** How far back the list fills on its own, and the row ceiling that stops a
 * noisier set of feeds filling the page forever. MEASURED on three feeds
 * (2026-09-17): two days took 2,800 rows and 16 seconds, arriving in pages
 * behind the first one; at that size the list scrolled in 28ms and refiltered
 * in 138ms. THREE DAYS since 2026-09-18 (the owner's call, "always as a
 * minimum"), so the ceiling rose with it: it sits well above three days'
 * rows rather than under them. Past it, Load older stories takes over. */
const FILL_HOURS = 72
const FILL_MAX_ROWS = 8000
// THE BACKFILL PAGE IS THE ROUTE'S CAP, NOT A FIFTH OF IT (2026-09-25, #74,
// the reader watching the count climb: "I see that its increasing as i
// reload, why cant i have it all at once").
//
// This page has its OWN pager, separate from lib/olderNews — so both had to
// be raised, and changing only the shared one left this unchanged and the
// count still climbing. At a hundred a page, covering a busy 72 hours is
// about thirty-six round trips, each paying the reader's own distance to
// the server (~110-250ms) whatever it carries.
//
// MEASURED on one page: 100 stories is 15KB gzipped in 16ms, 500 is 76KB in
// 31ms — five times the rows for 1.9 times the server time, because the
// trip dominates and the rows are cheap. `api_news` caps a page at 500, so
// asking for less than that just buys more trips.
//
// The LIVE query stays at 300: that one is refetched every sixty seconds by
// every open tab, and it is the payload the note below is about. These
// pages are read once.
const FILL_PAGE = 500

export default function NewsPage() {
  const { data, error } = useNews()
  const oneColumn = useOneColumn()
  const [query, setQuery] = useState("")
  // TAGGED ONLY (2026-11-23, the owner: "I am not able to search only based
  // on symbols"): the box becomes a list of tickers and a story is kept only
  // when a feed tagged it with one of them — no headline that merely names
  // the company, no story related in meaning (lib/newsMatch.tickersIn).
  const [taggedOnly, setTaggedOnly] = useState(false)
  // The open story lives in ?article= — that is what lets every news row on
  // every OTHER screen link straight into this reader, and what makes an
  // open story shareable and reload-safe.
  const [params, setParams] = useSearchParams()
  const openId = params.get("article")
  const setOpenId = (id: string) => {
    const next = new URLSearchParams(params)
    next.set("article", id)
    setParams(next, { replace: true })
  }
  const err = error ? String(error.message ?? error) : null

  // Arriving from another screen's headline with ?article= in the URL: bring
  // that row into view once. When there was no ?article= on arrival, mark it
  // already done so clicking a headline inside the list does not jump the
  // reader's scroll position.
  const arrived = useRef(!params.get("article"))

  // Older pages the reader loaded below the window, and a search of all
  // stored news that replaces the list while it is open (2026-09-15).
  const [older, setOlder] = useState<NewsArticle[]>([])
  const [olderState, setOlderState] = useState<"idle" | "loading" | "end" | "error">("idle")
  const [search, setSearch] = useState<{ q: string; rows: NewsArticle[] | null } | null>(null)
  const window_ = data?.articles ?? []
  const articles = useMemo(() => {
    if (search) return search.rows ?? []
    const seen = new Set(window_.map(a => a.article_id))
    return [...window_, ...older.filter(a => !seen.has(a.article_id))]
  }, [window_, older, search])
  const loadOlder = async () => {
    const last = articles[articles.length - 1]?.published_at
    if (!last || olderState === "loading") return
    setOlderState("loading")
    try {
      const page = await api.newsPage({ before: last, limit: FILL_PAGE })
      setOlder(o => [...o, ...page.articles])
      setOlderState(page.articles.length ? "idle" : "end")
    } catch {
      setOlderState("error")
    }
  }

  // THREE DAYS ARE THERE BEFORE THE READER ASKS (two from 2026-09-17, three
  // from 2026-09-18 — the owner's calls). The first response is one page —
  // 500 stories spanned 5.6 hours on this reader's three feeds, so the window
  // runs to thousands of stories and several megabytes, which
  // is not a payload to send on a 60-second poll. So the page keeps pulling
  // pages in the background until the oldest story it holds is older than
  // the window, and the poll keeps refetching only the first page.
  useEffect(() => {
    if (search || olderState !== "idle" || !window_.length) return
    const oldest = articles[articles.length - 1]?.published_at
    if (!oldest) return
    if (Date.now() - Date.parse(oldest) >= FILL_HOURS * 3_600_000) return
    if (articles.length >= FILL_MAX_ROWS) return      // the button takes it from here
    void loadOlder()
  }, [articles, olderState, search, window_.length])
  const runSearch = async () => {
    const q = query.trim()
    if (q.length < 2) return
    const syms = taggedOnly ? tickersIn(q) : []
    if (taggedOnly && !syms.length) return
    setSearch({ q, rows: null })
    try {
      // Tagged only asks for each ticker's OWN stories — the store's index by
      // ticker, which also asks the feed when it holds few — rather than a
      // word search over everything.
      const rows = taggedOnly
        ? (await Promise.all(syms.map(symbol => api.newsPage({ symbol, limit: 100 }))))
            .flatMap(p => p.articles)
            .filter((a, i, all) => all.findIndex(b => b.article_id === a.article_id) === i)
            .sort((a, b) => (b.published_at ?? "").localeCompare(a.published_at ?? ""))
        : (await api.newsPage({ q, limit: 100 })).articles
      setSearch(cur => (cur?.q === q ? { q, rows } : cur))
    } catch {
      setSearch(cur => (cur?.q === q ? { q, rows: [] } : cur))
    }
  }

  // Narrowing: stories naming a stock on the board, and one source.
  const { symbols: boardSymbols } = useBoardSymbols()
  const [onBoard, setOnBoard] = useState(false)
  const [source, setSource] = useState("")
  // WHO WROTE IT and WHICH FEED BROUGHT IT are different questions, and one
  // picker answering the first was read as answering the second (2026-09-22,
  // the reader: "why does it show more data sources if only alpaca is
  // used?"). A feed like Alpha Vantage's is an AGGREGATOR — one connection
  // delivers 24/7 Wall St., CNBC, Yahoo Finance and the rest — so a list of
  // thirty publishers on one feed is correct and looked alarming.
  const [feed, setFeed] = useState("")
  // WHAT ARRIVED BEFORE THE OFFICIAL RECORD (2026-09-28, the owner: "I want
  // what we get earlier than the official in news by other providers"). A
  // company's own wire release beat its own 8-K by 10 minutes to three and a
  // half hours in every case measured that day, so this is the early copy of
  // the same events the SEC scopes below carry late.
  // WHAT A STORY IS ABOUT, from the publisher's own channel (2026-09-29).
  // A refinement like the wire filter, not a view: it narrows the list
  // rather than replacing it, and composes with everything beside it.
  const [kind, setKind] = useState<StoryKind | "">("")
  // POSTS ARE NOT STORIES, AND THIS PAGE COULD NOT SHOW THEM (2026-09-23,
  // the reader: "not able to filter and see only this in news"). They ride
  // the news TILE mixed into the stream, but every filter lives here — and a
  // post has no publisher, no feed and no ticker to filter BY, so it cannot
  // join the pickers above. It gets a view of its own: the list becomes the
  // posts, and the controls that cannot apply are disabled rather than left
  // looking as though they did.
  const sources = useMemo(() => [...new Set(articles.map(a => a.source).filter((x): x is string => !!x))].sort(), [articles])
  const feeds = useMemo(
    () => [...new Set(articles.flatMap(a => a.feeds ?? []))].sort(),
    [articles],
  )
  // As typed: a ticker in capitals is matched exactly (lib/newsMatch).
  const needle = search ? "" : query.trim()
  // The companies the words name, resolved off the SEC list by the server,
  // so "robinhood" also keeps stories tagged HOOD. A config read, cached.
  const companies = useQuery({
    queryKey: ["newsTerms", needle],
    queryFn: ({ signal }) => on(signal).newsTerms(needle),
    enabled: needle.length >= 2 && !taggedOnly,
    staleTime: Infinity,
  }).data
  // Stories related in MEANING to what is typed (2026-09-19): asked of the
  // server once typing pauses, and added under the word matches marked
  // "related". Newest first with the rest — found by meaning, never ranked.
  const [meant, setMeant] = useState("")
  useEffect(() => {
    const t = setTimeout(() => setMeant(needle.length >= 3 && !taggedOnly ? needle : ""), 450)
    return () => clearTimeout(t)
  }, [needle, taggedOnly])
  const related = useQuery({
    queryKey: ["newsRelated", meant],
    queryFn: ({ signal }) => on(signal).newsRelated(meant),
    enabled: meant.length >= 3,
    staleTime: 60_000,
  }).data?.articles
  const shown = useMemo(() => {
    const board = new Set(boardSymbols.map(s => s.toUpperCase()))
    const keep = (a: NewsArticle) =>
      (!onBoard || a.tickers.some(t => board.has(t.toUpperCase())))
      && (!source || a.source === source)
      && (!feed || (a.feeds ?? []).includes(feed))
      && (!kind || storyKind(a) === kind)
    if (taggedOnly && needle) {
      const syms = tickersIn(needle)
      return articles.filter(a => keep(a) && taggedWith(a, syms))
    }
    // Whole words, their forms, and the companies the words name.
    const words = articles.filter(a => keep(a) && (!needle || matchesStory(needle, a, companies)))
    if (!needle || meant !== needle || !related?.length) return words
    const have = new Set(words.map(a => a.article_id))
    const extra = related.filter(a => !have.has(a.article_id) && keep(a))
    return [...words, ...extra].sort((a, b) => (b.published_at ?? "").localeCompare(a.published_at ?? ""))
    // `feed` WAS MISSING HERE (2026-09-28, the reader: "not working" with the
    // feed picker reading fmp). `keep` reads it, so without it in the
    // dependencies the memo never recomputed: the picker changed, the state
    // changed, and `shown` stayed the array from before. The publisher picker
    // beside it worked throughout because `source` was listed — which is what
    // made the fault look like "FMP is broken" rather than "one filter is".
    // Every name `keep` and the body read belongs in this list.
  }, [articles, needle, companies, onBoard, source, feed, kind, boardSymbols, meant, related, taggedOnly])
  const open = articles.find(a => a.article_id === openId) ?? window_.find(a => a.article_id === openId) ?? null

  // The list renders only what is on screen (#81). 104px is what a row
  // measured on the owner's board — an estimate only, corrected per row as
  // each one is seen. A change of filter is a different list, so the
  // measurements are thrown away with it.
  // Group near-duplicate wire headlines within 12 hours under the newest
  // story, keeping strict newest-first order and an expandable "+N similar"
  // list so no story is lost (2026-12-13).
  const groups = useMemo(() => groupSimilarStories(shown), [shown])
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({})
  const filterResetKey = `${needle}|${taggedOnly}|${onBoard}|${source}|${feed}|${kind}|${search?.q ?? ""}`
  const win = useWindowedRows({
    count: groups.length,
    estimate: 104,
    resetKey: filterResetKey,
  })

  // ARRIVING WITH A STORY IN THE URL scrolls to it once. It is placed by
  // arithmetic rather than by calling scrollIntoView on its element,
  // because the row of a story further down the list has no element until
  // the list has been scrolled near it — which is the whole point of
  // rendering only a window.
  useEffect(() => {
    if (arrived.current || !openId || !groups.length) return
    const i = groups.findIndex(g => g.lead.article_id === openId || g.similar.some(s => s.article_id === openId))
    if (i < 0) return
    arrived.current = true
    win.scrollToIndex(i)
  }, [openId, groups, win])

  // Stories about the board's stocks stand out with a bar at their edge. They
  // used to carry a red "New" mark as well when published since the last visit
  // (2026-09-15); that was REMOVED 2026-12-12 (the owner: "remove this, we have
  // filter for that anyways" — the On my board filter is the way to see them).
  // The rail's "N new" went with it (2026-12-12), so nothing records visits.
  const board = useMemo(() => boardStories(articles, boardSymbols, null), [articles, boardSymbols])

  // One request serves the counts here, the list when a filings scope is
  // picked, and the "Just filed" panel beside it — they share a query key.
  // ONLY THE KINDS THE WINDOW ACTUALLY HOLDS, with their counts — a picker
  // offering a kind with nothing behind it is the same fault as a key prompt
  // for a vendor the reader is already holding. Ordered by count, which is a
  // measured number on each row rather than a ranking of what matters.
  const kinds = useMemo(() => {
    const n = new Map<StoryKind, number>()
    for (const a of articles) {
      const k = storyKind(a)
      if (k) n.set(k, (n.get(k) ?? 0) + 1)
    }
    return [...n.entries()].sort((a, b) => b[1] - a[1] || KIND_LABEL[a[0]].localeCompare(KIND_LABEL[b[0]]))
  }, [articles])
  // The states this list can be in, narrowest last. Picking one clears the
  // other, because they exclude each other — a post carries no ticker, so
  // it can never be "on my board".
  const views = [
    {
      id: "all", label: "All news", off: false,
      why: "Every story in your window",
    },
    {
      id: "board",
      label: `On my board${board.onBoard.size ? ` · ${board.onBoard.size}` : ""}`,
      off: boardSymbols.length === 0,
      why: boardSymbols.length ? `Only stories naming ${boardSymbols.join(", ")}` : "Add chips to the board to use this",
    },
  ]

  const closeStory = () => {
    const next = new URLSearchParams(params)
    next.delete("article")
    setParams(next, { replace: true })
  }
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const [digest, setDigest] = useState<NewsDigest | null>(null)
  const digestMut = useMutation({
    mutationFn: (force: boolean) => {
      const label = needle.trim()
        ? `News: ${needle.trim()}`
        : kind ? KIND_LABEL[kind]
        : onBoard ? "Board news"
        : source ? source
        : "Market news"
      const batch = groups.slice(0, 45).map(g => ({
        article_id: g.lead.article_id,
        title: g.lead.title,
        source: g.lead.source,
        published_at: g.lead.published_at,
        summary: g.lead.summary,
        url: g.lead.url,
        tickers: g.lead.tickers,
      }))
      return api.newsDigest(batch, label, force)
    },
    onSuccess: data => setDigest(data),
  })
  const readingInList = oneColumn && open != null
  const rememberScroll = useReturnScroll({
    reading: readingInList,
    resetKey: filterResetKey,
    getTop: win.scrollTop,
    setTop: win.scrollTo,
  })
  const openStory = (id: string) => {
    if (oneColumn) rememberScroll()
    setOpenId(id)
  }

  // The reader appears when a headline is pressed and not before (the
  // reader's call, 2026-09-11 — the same shape as the earnings insights
  // box); the list takes the full width until then, and a double-click on
  // the open headline closes it again.
  const listPanel = (
      <Widget
        span={open ? 7 : 12}
        title={readingInList ? "Reader" : "Market news"}
        subtitle={readingInList ? undefined
          : search ? `search of all stored news for “${search.q}”${search.rows ? ` · ${search.rows.length} stories` : " · searching…"}`
          : data ? `${articles.length} stories, newest first · new stories arrive as they publish` : "loading…"}
        scroll="fit"
        scrollRef={win.attach}
        // THE CONTROLS MUST NOT SCROLL AWAY WITH THE ROWS THEY LABEL
        // (2026-09-29, the owner: "dont scroll these at the top too"). They
        // were inside the scrolling body, so a reader a few hundred stories
        // down had no filter box, no view menu and no count — on a list whose
        // window runs to thousands. `toolbar` is the row Widget already keeps
        // between the header and the scroller for exactly this, and it WRAPS
        // rather than scrolling sideways because it holds a menu: a clipping
        // box renders a drop-down outside itself, where it simply never
        // appears (#77).
        toolbarWraps
        toolbar={readingInList ? undefined : (<>
        {/* A LIVE CONTROL THAT DOES NOTHING IS A CONTROL THAT LIES
            (2026-09-29, found while moving the filings scopes out). The four
            pickers beside this were switched off under a scope that replaces
            the list; this one never was, so typing here under Posts filtered
            stories nobody could see while the posts stood unchanged. Same
            fault as the movers floors that were offered, sent and silently
            dropped (#101). */}
        <input
          value={query}
          onChange={e => { setQuery(e.target.value); if (search) setSearch(null) }}
          onKeyDown={e => { if (e.key === "Enter") void runSearch() }}
          placeholder={taggedOnly ? "Tickers — NVDA, AAPL" : "Filter — ticker, word or source"}
          aria-label="Filter the headlines"
          title={taggedOnly
            ? "Only stories a feed tagged with one of these tickers; Enter searches all stored news for them"
            : "Filters the list as you type; Enter searches all stored news"}
          className={`${fieldCls} w-64`}
        />
        <Btn variant="ghost" active={taggedOnly}
             onClick={() => { setTaggedOnly(on => !on); if (search) setSearch(null) }}
             title={taggedOnly
               ? "Showing only stories tagged with the tickers typed. Press to search words, company names and related stories again"
               : "Show only stories tagged with the tickers typed: one or more, separated by spaces or commas, with or without $"}>
          Tagged only
        </Btn>
        {query.trim().length >= 2 && !search && (
          <Btn variant="ghost" onClick={() => void runSearch()} title="Search every story stored for you, not only the list">
            Search all
          </Btn>
        )}
        {(query || search) && <Btn variant="ghost" onClick={() => { setQuery(""); setSearch(null) }}>Clear</Btn>}
        {/* FOUR PICKERS THAT LOOK LIKE FOUR PICKERS (2026-09-29, the owner:
            "make all button look similiar, one is odd"). This was a menu
            button — 24px and transparent in a row of 28px filled selects —
            because it once held three views. Posts left for its own page, so
            it holds TWO, and a drop-down menu for two choices was both odd to
            look at and more machinery than the choice deserves.
            It is still ONE control rather than two toggles (#73): the views
            exclude each other. What it is NOT is the same axis as the three
            beside it — those REFINE whatever view is showing, and this picks
            the view — which is why it keeps its own label and leads the row. */}
        <select value={onBoard ? "board" : "all"}
                onChange={e => setOnBoard(e.target.value === "board")}
                aria-label="View" title="What this list shows"
                className="h-[28px] border border-border bg-panel px-1.5 text-caption text-foreground">
          {views.map(v => (
            <option key={v.id} value={v.id} disabled={v.off} title={v.why}>{v.label}</option>
          ))}
        </select>
        <select value={source} onChange={e => setSource(e.target.value)} aria-label="Publisher"
                title="Who wrote the story. One feed can carry many publishers — an aggregating feed delivers dozens"
                className="h-[28px] border border-border bg-panel px-1.5 text-caption text-foreground">
          <option value="">All publishers</option>
          {sources.map(src => <option key={src} value={src}>{src}</option>)}
        </select>
        {/* Only worth a control when more than one feed actually delivered
            into the window; on a single feed it would be a picker with one
            choice. */}
        {feeds.length > 1 && (
          <select value={feed} onChange={e => setFeed(e.target.value)} aria-label="Feed"
                  title="Which of your feeds delivered the story — the connection it came down, not who wrote it"
                  className="h-[28px] border border-border bg-panel px-1.5 text-caption text-foreground">
            <option value="">All feeds</option>
            {feeds.map(f => <option key={f} value={f}>{vendorLabel(f) ?? f}</option>)}
          </select>
        )}
        {/* The publisher's own channel, so the reader can see what a story is
            before opening it. Unlabelled stories stay in the list under
            "All kinds" — a story we cannot name is not a story we hide. */}
        {kinds.length > 1 && (
          <select value={kind} onChange={e => setKind(e.target.value as StoryKind | "")}
                  aria-label="Kind"
                  title="What the story is about, as the publisher filed it — its own channel, not our reading of the text"
                  className="h-[28px] border border-border bg-panel px-1.5 text-caption text-foreground">
            <option value="">All kinds</option>
            {kinds.map(([k, n]) => <option key={k} value={k}>{`${KIND_LABEL[k]} · ${n}`}</option>)}
          </select>
        )}
        {aiOn && shown.length > 0 && (
          <Btn
            size="sm"
            variant={digest ? "default" : "strong"}
            disabled={digestMut.isPending}
            onClick={() => digestMut.mutate(Boolean(digest))}
          >
            <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
            {digestMut.isPending ? "Digesting" : digest ? "Refresh digest" : "Digest feed"}
          </Btn>
        )}
        <span className="tnum ml-auto text-caption text-muted-foreground">
          {`${shown.length} / ${articles.length}`}
        </span>
        </>)}
        // Not expandable, same as the Reader beside it: the list and the
        // reader ARE this page's layout, and full-width for either one just
        // hides the other.
       
      >
        {readingInList ? (
          <NewsReader article={open} onBack={closeStory} />
        ) : (<>
        <NewsDigestBar
          digest={digest}
          error={digestMut.isError ? String((digestMut.error as Error)?.message ?? digestMut.error) : null}
          onClose={() => { setDigest(null); digestMut.reset() }}
        />
        {err && <QueryFailure error={error}>{err}</QueryFailure>}
        {!err && !data && <Empty>loading…</Empty>}
        {!err && data && shown.length === 0 && !(search && !search.rows) && (
          <Empty>{search ? `no stored story matches “${search.q}”`
            : taggedOnly && needle && !tickersIn(needle).length ? "type one or more tickers, such as NVDA, AAPL"
            : taggedOnly && needle ? `no story in the list is tagged ${tickersIn(needle).join(", ")}; Enter searches all stored news`
            : needle || onBoard || source || feed ? "nothing matches these filters" : "no news in the window"}</Empty>
        )}
        {!err && data && shown.length === 0 && articles.length === 0 && !(search && !search.rows) && <NewsFeedStatus />}
        {!err && shown.length > 0 && (
          // ONLY THE ROWS ON SCREEN (#81). Every story used to be a real row:
          // at 800 stories that was 7,394 nodes and 676ms of blocked main
          // thread on arrival, and the reader's window runs to thousands
          // while the backfill keeps re-rendering the lot. The blank bands
          // above and below stand in for the rest, so the scrollbar still
          // measures the whole list.
          // overflow-anchor OFF: the browser tries to hold your visual place
          // when content above the viewport changes size, and the spacer
          // above IS content above the viewport changing size. Scrolling
          // back to the top was silently undone by it — measured going to 0
          // and coming back to 59,355px.
          <ul style={{ paddingTop: win.padTop, paddingBottom: win.padBottom, overflowAnchor: "none" }}>
            {groups.slice(win.start, win.end).map(({ lead: a, similar }, i) => {
              const index = win.start + i
              const on = a.article_id === openId
              const groupOpen = !!expandedGroups[a.article_id]
              return (
                <li key={a.article_id} ref={win.measure(index)}
                    className={`row-rule ${on ? "bg-row-selected" : "hover:bg-foreground/5"} ${
                      board.onBoard.has(a.article_id) ? "shadow-[inset_3px_0_0_var(--accent)]" : ""}`}>
                  <button
                    type="button"
                    onClick={() => openStory(a.article_id)}
                    onDoubleClick={() => { if (on) closeStory() }}
                    aria-current={on ? "true" : undefined}
                    className={`block w-full px-3 py-3 text-left`}
                  >
                    <span className="mb-1.5 flex flex-wrap items-baseline gap-x-2 gap-y-1 text-label font-medium">
                      <HeadlineTickers symbols={a.tickers} />
                      {/* WHAT IT IS, BEFORE READING IT (2026-09-29). Muted and
                          after the tickers: it is an aid to skimming, not a
                          claim about the story, and it must not compete with
                          the headline it sits above. A story whose kind we
                          cannot name simply has no chip. */}
                      {(() => { const k = storyKind(a); return k ? (
                        <span className="text-muted-foreground"
                              title={`Filed by ${a.source} under its own “${KIND_LABEL[k]}” channel — the publisher's classification, not ours`}>
                          {KIND_LABEL[k]}
                        </span>
                      ) : null })()}
                      {/* The publisher, with the feed that delivered it on
                          hover — the two are different and the name alone
                          cannot say which it is (2026-09-22). */}
                      <span className="text-accent-700"
                            title={a.feeds?.length
                              ? `Published by ${a.source} · delivered by ${a.feeds.join(" and ")}`
                              : `Published by ${a.source}`}>{a.source}</span>
                      {a.why === "related" && (
                        <span className="text-muted-foreground" title="Found by meaning, not by the words you typed">related</span>
                      )}
                      {a.published_at && (
                        <span className="normal-case tracking-normal text-muted-foreground">
                          {newsTime(a.published_at)}
                        </span>
                      )}
                    </span>
                    <span className="block text-body font-semibold leading-[1.3]">{a.title}</span>
                    {a.summary && (
                      <span className="mt-1 line-clamp-2 block text-caption leading-[1.4] text-muted-foreground">
                        {a.summary}
                      </span>
                    )}
                  </button>
                  {similar.length > 0 && (
                    <div className="px-3 pb-2.5">
                      <button
                        type="button"
                        onClick={() => setExpandedGroups(cur => ({ ...cur, [a.article_id]: !cur[a.article_id] }))}
                        className="text-label font-medium text-muted-foreground hover:text-foreground hover:underline"
                      >
                        {groupOpen ? `Hide ${similar.length} similar` : `+${similar.length} similar`}
                      </button>
                      {groupOpen && (
                        <ul className="mt-1.5 space-y-1 border-l-2 border-row-rule pl-2.5">
                          {similar.map(s => (
                            <li key={s.article_id}>
                              <button
                                type="button"
                                onClick={() => openStory(s.article_id)}
                                className={`block w-full rounded-xs px-1.5 py-1 text-left text-caption hover:bg-foreground/5 ${
                                  s.article_id === openId ? "bg-row-selected font-semibold text-foreground" : "text-muted-foreground"
                                }`}
                              >
                                <span className="mr-1.5 font-medium text-accent-700">{s.source}</span>
                                <span className="mr-1.5">{newsTime(s.published_at)}</span>
                                <span className="text-foreground">{s.title}</span>
                              </button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        )}
        {!err && data && !search && articles.length > 0 && (
          <div className="flex items-center justify-center gap-2 border-t border-row-rule px-3 py-3 text-caption text-muted-foreground">
            {olderState === "end" ? "no older stories from your feeds"
              : <Btn variant="ghost" onClick={() => void loadOlder()} disabled={olderState === "loading"}>
                  {olderState === "loading" ? "loading older stories…" : olderState === "error" ? "Couldn't load — try again" : "Load older stories"}
                </Btn>}
            {/* The way back out of a long list, as on every other news
                surface: drop what was paged in and return to the window. */}
            {older.length > 0 && (
              <Btn variant="ghost" onClick={() => { setOlder([]); setOlderState("idle") }}
                   disabled={olderState === "loading"}>Show less</Btn>
            )}
          </div>
        )}
        </>)}
      </Widget>
  )

  const readerPanel = open ? (
      <Widget
        span={5}
        title="Reader"
        scroll="fit"
       
        actions={
          <button type="button" aria-label="Close the reader" title="Close"
            onClick={closeStory}
            className={btnCls({ icon: true })}>
            <X className="h-[13px] w-[13px]" />
          </button>
        }
      >
        <NewsReader article={open} />
      </Widget>
  ) : null

  return (
    <ComposedBoard
      page="news"
      // THE "JUST FILED" PANEL WENT WITH THE SCOPES (2026-09-29). Filings were
      // put on this page on 2026-09-28 because they cover exactly where the
      // wire is silent — a company must file within four business days and is
      // never obliged to publicise — and that reason still holds; it is now
      // the whole argument for /filings being its own page rather than for a
      // second copy of the same list crowding the reader beside the stories.
      panels={oneColumn
        ? [{ id: "list", label: "Market news", node: listPanel }]
        : [
            { id: "list", label: "Market news", node: listPanel },
            { id: "reader", label: "Reader", node: readerPanel },
          ]}
    />
  )
}
