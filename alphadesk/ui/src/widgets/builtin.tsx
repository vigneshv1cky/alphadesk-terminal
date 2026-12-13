import { useCallback, useMemo, useRef, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { QueryFailure } from "@/components/KeyPrompt"
import { HeadlineTickers } from "@/components/HeadlineTickers"
import { NewsFeedStatus } from "@/components/NewsFeedStatus"
import { NewsReader } from "@/components/NewsReader"
import { OlderNews } from "@/components/OlderNews"
import { on, type NewsArticle, type SocialPost } from "@/lib/api"
import { useBoardSymbols } from "@/lib/boardSymbols"
import { useNews, useSymbolNews } from "@/lib/queries"
import { useOlderNews } from "@/lib/olderNews"
import { Empty, Widget, menuItemCls } from "@/components/terminal"
import { Menu } from "@/components/ChartToolbar"
import { cn } from "@/lib/utils"
import { registerWidget } from "@/widgets/registry"
import { TILE_BODY_HEIGHT } from "@/widgets/tile"
import { newsTime } from "@/lib/newsClock"
import { usePersistedState } from "@/lib/keptState"
import { useReturnScroll } from "@/lib/scrollReturn"

/** The tiles AlphaDesk ships with.
 *
 * Each is an ordinary component that fetches its own data and registers
 * itself at import time. A plugin adds a tile the same way; re-registering a
 * built-in id replaces it. Ordering leaves gaps so third-party tiles can slot
 * between these without renumbering.
 */

// HALF THE ROW BY DEFAULT, so it sits beside the chart on the Markets
// board. Every other caller passes its own span, so this default is the
// registry's render and nothing else.
type NewsView = { all: boolean; kind: "all" | "news" | "posts" }
const isNewsView = (v: unknown): v is NewsView => !!v && typeof v === "object"
  && typeof (v as NewsView).all === "boolean" && ["all", "news", "posts"].includes((v as NewsView).kind)

export function NewsTape({ span = 6 }: {
  /** The markets board runs this full width; the news view runs it at 4 as the
   * secondary column beside the window, the way their news view puts a
   * headline list beside the main list. */
  span?: number
}) {
  const news = useNews()
  // The board's marked chip scopes this tile like every other (feedback,
  // 2026-09-02): with a symbol active, only stories naming it — the whole
  // window stays one click away on the toggle.
  const { active } = useBoardSymbols()
  // The tile's view is REMEMBERED (2026-10-15, the owner): which list it shows
  // survives a reload, a page change and a phone suspending the tab.
  const [view, setView] = usePersistedState<NewsView>("alphadesk.newsTape.view", { all: false, kind: "all" }, isNewsView)
  const showAll = view.all
  const scoped = !!active && !showAll
  // One row per ARTICLE — /api/news dedupes server-side, so a story naming
  // six tickers is one row with six chips, not six rows.
  //
  // Older stories page in on request through the shared pager, the same one
  // the symbol panel and the news view use (2026-09-16). The 60-row cap is
  // what the tile shows unasked; each press of Load older raises it by what
  // it read, and Show less returns the tile to the live window.
  //
  // Scoped, the tile reads the symbol's OWN window from the server
  // (2026-09-18): the shared list is the newest 500 stories of every feed,
  // a few hours, and filtering it showed XLK one headline of its six.
  const matches = useCallback((h: NewsArticle) => h.tickers.includes(active), [active])
  const symbolNews = useSymbolNews(scoped ? active : "")
  const base = scoped ? (symbolNews.data?.articles ?? []) : (news.data?.articles ?? [])
  const { shown, older, state, loadMore, reset } = useOlderNews(base, scoped ? matches : undefined, scoped ? active : undefined)
  const headlines = shown.slice(0, 60 + older.length)
  // Reading happens IN the tile: a click swaps the list for the reader, and
  // the back row swaps it back. No navigation — the board stays where it is.
  // THE OPEN ARTICLE IS HELD, NOT LOOKED UP (2026-09-23, the reader:
  // "articles not staying in the board"). It was found by id in the list on
  // screen, so anything that changed the list closed the reader — and since
  // a ticker chip now scopes the board, opening a story and then picking one
  // of its symbols would have shut the story in the act of following it.
  const [open, setOpen] = useState<NewsArticle | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const kind = view.kind
  const rememberScroll = useReturnScroll({
    reading: open != null,
    resetKey: `${active}|${scoped}|${kind}`,
    getTop: () => scrollRef.current?.scrollTop ?? 0,
    setTop: y => { if (scrollRef.current) scrollRef.current.scrollTop = y },
  })
  const setOpenId = (h: NewsArticle | null) => {
    if (h) rememberScroll()
    setOpen(h)
  }
  // SOCIAL POSTS RIDE IN THE NEWS LIST (2026-09-23), newest first among the
  // stories, and only on the whole window: a post carries no ticker — the
  // source deliberately reads none out of its text — so it can never belong
  // to a scoped symbol without asserting something nobody verified.
  //
  // They are NOT stories. They are not in the window, not deduplicated, not
  // searchable, and nobody is accountable for one. Every row says so and
  // opens the post itself rather than the reader, which is for text a feed
  // licensed to this reader.
  // WHICH KIND OF ROW THE LIST SHOWS (2026-09-23, the reader: "cant filter
  // official posts in Market news"). Posts were mixed into the stream with
  // no way to take them out, so a tile called Market News could not be made
  // to show only news. Three states, because both directions are wanted: the
  // mixed stream, the stories alone, and the posts alone.
  // ASKED WHETHER OR NOT THE TILE IS SCOPED (2026-09-23, the reader: "I
  // dont see any from trumpstruth.org"). This was gated on the tile being
  // UNSCOPED, and the tile is scoped whenever a chip is marked on the board
  // — which is the normal state — so on a working, switched-on source the
  // tile never learned a single post existed, and the control that would
  // have shown them was hidden by the same condition. A post still never
  // RIDES IN a scoped list (see the merge below); knowing they are there is
  // a different thing from showing them under a ticker they do not carry.
  const posts = useQuery({
    queryKey: ["social-posts"],
    queryFn: ({ signal }) => on(signal).socialPosts(20),
    staleTime: 60_000,
    refetchInterval: 2 * 60_000,
    refetchIntervalInBackground: true,
    retry: false,
  })
  // A SWITCHED-OFF SOURCE TAKES ITS PAST DATA WITH IT (2026-09-23, the
  // reader: "even past data should not be shown when turned off"). Switching
  // it off invalidates every query, but a refetch that FAILS keeps the last
  // successful answer beside the error — so the posts already on screen
  // stayed on screen, from a source that was no longer connected. An errored
  // query has no posts, full stop.
  const livePosts = posts.isError ? [] : posts.data?.posts ?? []
  const hasPosts = livePosts.length > 0
  const feed = useMemo(() => {
    const rows: { at: number; story?: NewsArticle; post?: SocialPost }[] =
      headlines.map(h => ({ at: Date.parse(h.published_at ?? "") || 0, story: h }))
    for (const post of (scoped || kind === "news" ? [] : livePosts)) {
      rows.push({ at: Date.parse(post.at) || 0, post })
    }
    // NO FLOOR (2026-09-23). A post older than the oldest story on screen
    // used to be dropped, on the reasoning that it would look like news
    // nobody reported. The effect was that posts appeared or vanished
    // depending on how far back the story list happened to reach: with 60
    // headlines from this morning, every post from earlier disappeared and
    // the tile looked broken. Sorting by time is honest on its own — an
    // older post simply sits below the stories it is older than.
    return rows
      .filter(r => (kind === "posts" ? !!r.post : true))
      .sort((a, b) => b.at - a.at)
  }, [headlines, livePosts, scoped, kind])
  // The states this tile can actually be in, in the order a reader reads
  // them: narrowest first. Scoping and posts are mutually exclusive, so
  // picking a post view leaves the scope rather than quietly showing
  // nothing — the label is then true of what appears.
  const views = [
    ...(active ? [{
      id: "symbol", label: active, on: scoped,
      why: `Only stories naming ${active}`,
      pick: () => setView({ all: false, kind: "news" }),
    }] : []),
    {
      id: "news", label: active ? "All news" : "News", on: !scoped && kind === "news",
      why: "Stories from the feeds you keyed — nothing unverified",
      pick: () => setView({ all: true, kind: "news" }),
    },
    ...(hasPosts ? [{
      id: "all", label: "News and posts", on: !scoped && kind === "all",
      why: "Stories and posts together, newest first. A post carries no ticker, so this shows the whole window",
      pick: () => setView({ all: true, kind: "all" }),
    }, {
      id: "posts", label: `Posts · ${livePosts.length}`, on: !scoped && kind === "posts",
      why: "Social posts only. Nobody is accountable for one. A post carries no ticker, so this shows the whole window",
      pick: () => setView({ all: true, kind: "posts" }),
    }] : []),
  ]

  return (
  <Widget
    span={span}
    title={scoped ? `${active} News` : "Market News"}
    subtitle={kind === "posts" && !scoped
      ? `${livePosts.length} posts, newest first`
      : `${headlines.length} headlines, newest first`}
    scroll={TILE_BODY_HEIGHT}
    scrollRef={scrollRef}
    // The list fills its cap, so reserve it while loading rather than
    // growing into it and shoving the board down (2026-09-25, #72).
    minBody={news.isPending ? TILE_BODY_HEIGHT : undefined}
    actions={views.length > 1 ? (
      // ONE PICKER, NOT TWO ROWS OF TOGGLES (2026-09-25, the reader:
      // "multiple boxes to choose is confusing, make dropdowns or reduce
      // options"). The header carried five buttons across two unrelated
      // axes — scope (this symbol / all) beside kind (both / news / posts)
      // — with no separation and TWO of them lit at once, so five options
      // read as one exclusive set and neither axis was legible.
      //
      // They are not really two axes: a post carries no ticker, so nothing
      // that includes posts can also be scoped to a symbol. That leaves
      // FOUR reachable states, not six, and four states are a list. The
      // options that exist are the ones the reader can reach — the scoped
      // entry only with a chip marked, the post entries only where posts
      // actually arrived.
      <Menu label={views.find(v => v.on)?.label ?? "News"} align="right"
            title="What this list shows">
        {close => (
          <>
            {views.map(v => (
              <button key={v.id} type="button" role="menuitemradio" aria-checked={v.on}
                      title={v.why}
                      onClick={() => { v.pick(); close() }}
                      className={cn(menuItemCls, "justify-between gap-3")}>
                <span>{v.label}</span>
                {/* A picked row is a grey tick, never red (#283). */}
                <span className="text-muted-foreground">{v.on ? "✓" : ""}</span>
              </button>
            ))}
          </>
        )}
      </Menu>
    ) : undefined}
  >
    {open ? (
      <NewsReader article={open} onBack={() => setOpenId(null)} />
    ) : news.isError ? (
      <QueryFailure error={news.error}>the news window is unavailable right now</QueryFailure>
    ) : !news.data || (scoped && !symbolNews.data) ? (
      <Empty>loading…</Empty>
    // THE LIST IS EMPTY WHEN THE LIST IS EMPTY, not when the stories are:
    // on the Posts view there may be no stories at all and plenty to show.
    ) : feed.length === 0 ? (
      <div>
        <Empty>{kind === "posts" ? "no posts — switch the social source on from the Account page if it is off"
          : scoped ? `no ${active} news in the window` : "no news in the window"}</Empty>
        {kind !== "posts" && news.data && news.data.articles.length === 0 && <NewsFeedStatus />}
        <OlderNews state={state} onLoad={() => void loadMore()} onReset={reset} loaded={older.length}
                   subject={scoped ? "stories about this company" : "stories"} />
      </div>
    ) : (
      <ul>
        {/* The source/age line runs in the DEEP accent step, not the accent
            itself: accent-to-ground is tuned to 3:1, which is chrome-grade,
            and a body-size label needs the 700 step to clear the floor. */}
        {feed.map(({ story: h, post }, i) => (post ? (
          <li key={`post-${post.url ?? i}`} className="row-rule hover:bg-foreground/5">
            <a href={post.url ?? undefined} target="_blank" rel="noopener noreferrer"
               title={post.trust ?? undefined}
               className="block w-full px-3 py-3 text-left">
              <span className="mb-1.5 flex flex-wrap items-baseline gap-x-2 gap-y-1 text-label font-medium">
                {/* Where a story shows its tickers, a post shows that it is
                    one — and that nobody stands behind it. */}
                <span className="border border-border px-1 text-label font-semibold leading-[17px] tracking-ticker text-muted-foreground">
                  post
                </span>
                <span className="text-muted-foreground">{post.platform ?? "social"}</span>
                <span className="normal-case tracking-normal text-muted-foreground">{newsTime(post.at)}</span>
              </span>
              <span className="block text-body leading-[1.3] text-muted-foreground">
                      {post.no_text
                        ? <span className="italic">no text — a picture or video, posted without a caption. Open it to see.</span>
                        : post.text}
                    </span>
            </a>
          </li>
        ) : h ? (
          <li key={h.article_id} className="row-rule hover:bg-foreground/5">
            <button type="button" onClick={() => setOpenId(h)} className="block w-full px-3 py-3 text-left">
              <span className="mb-1.5 flex flex-wrap items-baseline gap-x-2 gap-y-1 text-label font-medium">
                <HeadlineTickers symbols={h.tickers} />
                <span className="text-accent-700">{h.source}</span>
                {h.published_at && (
                  <span className="normal-case tracking-normal text-muted-foreground">
                    {newsTime(h.published_at)}
                  </span>
                )}
              </span>
              <span className="block text-body font-semibold leading-[1.3]">{h.title}</span>
            </button>
          </li>
        ) : null))}
        <li>
          <OlderNews state={state} onLoad={() => void loadMore()} onReset={reset} loaded={older.length}
                     subject={scoped ? "stories about this company" : "stories"} />
        </li>
      </ul>
    )}
  </Widget>
  )
}

// Their Markets board is six panels: chart, equity overview, three movers and
// market news. The status strip, the window list and reporting-soon are not
// among them, and both of the latter now own a whole view (/news, /earnings),
// so they were duplicates that made the board ragged for no new information.
// Deleted rather than left unregistered — an unused component is a component
// nobody maintains. Git has them if a deployment wants the tiles back.
// NEWS LEADS THE MARKETS BOARD (2026-09-29, the owner's own arrangement):
// the headlines beside the chart of whatever the board is scoped to, then
// the company panels, then the movers. It sat at 30, below every mover.
registerWidget({ id: "news-tape", label: "Market news", order: 11, component: NewsTape })
