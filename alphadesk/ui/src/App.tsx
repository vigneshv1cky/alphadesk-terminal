import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react"
import { Menu, Monitor, Moon, Search, Sun } from "lucide-react"
import { BrowserRouter, Link, Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom"
import { api } from "@/lib/api"
import { useTheme } from "@/lib/theme"
import { useNarrowViewport } from "@/lib/viewport"
import { CommandPalette } from "@/components/CommandPalette"
import { AskDeskDrawer, AskHeaderButton } from "@/components/AskDeskDrawer"
import { LandingPage } from "@/components/LandingPage"
import { OPEN_MENU_EVENT, Sidebar } from "@/components/Sidebar"
import { SymbolStrip } from "@/components/SymbolStrip"
import { HeaderTips, btnCls } from "@/components/terminal"

// Lazy routes — each page is its own chunk, so it loads like a real page.
// Lazy routes — each page is its own chunk, so it loads like a real page.
//
// THE IMPORT IS NAMED SEPARATELY FROM THE ROUTE (2026-09-25, #80) so the
// same thunk can be called ahead of time. React's lazy() keeps its loader
// private, so a page declared only as lazy(() => import(...)) cannot be
// fetched before somebody navigates to it — and until it arrives the router
// holds the PREVIOUS page on screen, which is felt as a press that did
// nothing. Measured on the reader's own machine: Options answered a first
// press in 257ms and a second in 73ms, Profile 168ms then 81ms. The whole
// difference is the chunk.
const PAGE_IMPORTS = {
  DashboardPage: () => import("@/pages/DashboardPage"),
  RadarPage: () => import("@/pages/RadarPage"),
  CatalystsPage: () => import("@/pages/CatalystsPage"),
  NewsPage: () => import("@/pages/NewsPage"),
  FilingsPage: () => import("@/pages/FilingsPage"),
  PostsPage: () => import("@/pages/PostsPage"),
  AnalysisPage: () => import("@/pages/AnalysisPage"),
  SectorsPage: () => import("@/pages/SectorsPage"),
  PortfolioPage: () => import("@/pages/PortfolioPage"),
  EarningsPage: () => import("@/pages/EarningsPage"),
  CalendarsPage: () => import("@/pages/CalendarsPage"),
  AccountPage: () => import("@/pages/AccountPage"),
  AgentAccessPage: () => import("@/pages/AgentAccessPage"),
  ThemePage: () => import("@/pages/ThemePage"),
  OptionsPage: () => import("@/pages/OptionsPage"),
  CustomViewPage: () => import("@/pages/CustomViewPage"),
  TermsPage: () => import("@/pages/TermsPage"),
  PrivacyPage: () => import("@/pages/PrivacyPage"),
  DisclaimerPage: () => import("@/pages/DisclaimerPage"),
  AboutPage: () => import("@/pages/AboutPage"),
  CompanyPage: () => import("@/pages/CompanyPage"),
  ChartPage: () => import("@/pages/ChartPage"),
}

/** Fetched ahead in this order: the pages a reader moves between first. */
const WARM_ORDER: (keyof typeof PAGE_IMPORTS)[] = ["DashboardPage", "RadarPage", "CatalystsPage", "NewsPage", "FilingsPage", "PostsPage", "AnalysisPage", "SectorsPage", "ChartPage", "CompanyPage", "OptionsPage", "EarningsPage", "CalendarsPage", "PortfolioPage", "CustomViewPage", "AccountPage", "AgentAccessPage", "ThemePage", "TermsPage", "PrivacyPage", "DisclaimerPage", "AboutPage"]

const DashboardPage = lazy(PAGE_IMPORTS.DashboardPage)
const RadarPage = lazy(PAGE_IMPORTS.RadarPage)
const CatalystsPage = lazy(PAGE_IMPORTS.CatalystsPage)
const NewsPage = lazy(PAGE_IMPORTS.NewsPage)
const FilingsPage = lazy(PAGE_IMPORTS.FilingsPage)
const PostsPage = lazy(PAGE_IMPORTS.PostsPage)
const AnalysisPage = lazy(PAGE_IMPORTS.AnalysisPage)
const SectorsPage = lazy(PAGE_IMPORTS.SectorsPage)
const PortfolioPage = lazy(PAGE_IMPORTS.PortfolioPage)
const EarningsPage = lazy(PAGE_IMPORTS.EarningsPage)
const CalendarsPage = lazy(PAGE_IMPORTS.CalendarsPage)
const AccountPage = lazy(PAGE_IMPORTS.AccountPage)
const AgentAccessPage = lazy(PAGE_IMPORTS.AgentAccessPage)
const ThemePage = lazy(PAGE_IMPORTS.ThemePage)
const OptionsPage = lazy(PAGE_IMPORTS.OptionsPage)
const CustomViewPage = lazy(PAGE_IMPORTS.CustomViewPage)
const TermsPage = lazy(PAGE_IMPORTS.TermsPage)
const PrivacyPage = lazy(PAGE_IMPORTS.PrivacyPage)
const DisclaimerPage = lazy(PAGE_IMPORTS.DisclaimerPage)
const AboutPage = lazy(PAGE_IMPORTS.AboutPage)
const CompanyPage = lazy(PAGE_IMPORTS.CompanyPage)
const ChartPage = lazy(PAGE_IMPORTS.ChartPage)

/** Fetch every page's code while nothing else is happening.
 *
 * ONE AT A TIME, AND ONLY WHEN THE BROWSER IS IDLE. Firing eighteen imports
 * at once would be its own small storm, on a connection that is already
 * carrying a board's worth of data — the opposite of the point. Each import
 * waits for an idle moment, so this costs a reader nothing they can feel and
 * leaves navigation with nothing left to download.
 *
 * Failures are ignored on purpose: a chunk that cannot be fetched now is
 * fetched again by the route itself later, where there is a Suspense
 * boundary and an error boundary to handle it. Warming must never be able
 * to break a page it was only trying to make faster.
 */
let warmed = false
function warmPages() {
  // Development mounts every effect twice; two warmers would double every
  // request this is meant to remove.
  if (warmed) return
  warmed = true
  const idle: (cb: () => void) => void =
    typeof requestIdleCallback === "function"
      ? cb => requestIdleCallback(() => cb(), { timeout: 4000 })
      : cb => window.setTimeout(cb, 300)
  let i = 0
  const next = () => {
    if (i >= WARM_ORDER.length) return
    const load = PAGE_IMPORTS[WARM_ORDER[i++]]
    void load().catch(() => {}).then(() => idle(next))
  }
  idle(next)
}

const TITLES: Record<string, string> = {
  "/markets": "Markets · AlphaDesk",
  "/sectors": "Sectors · AlphaDesk",
  "/radar": "Radar · AlphaDesk",
  "/catalysts": "Catalysts · AlphaDesk",
  "/analysis": "Analysis · AlphaDesk",
  "/news": "News · AlphaDesk",
  "/filings": "Filings · AlphaDesk",
  "/posts": "Posts · AlphaDesk",
  "/portfolio": "Portfolio · AlphaDesk",
  "/earnings": "Earnings · AlphaDesk",
  "/calendars": "Calendars · AlphaDesk",
  "/account": "Account · AlphaDesk",
  "/terms": "Terms · AlphaDesk",
  "/privacy": "Privacy · AlphaDesk",
  "/disclaimer": "Not investment advice · AlphaDesk",
  "/about": "About · AlphaDesk",
  "/welcome": "AlphaDesk — research the market",
  "/profile": "Profile · AlphaDesk",
}

/** THE BOARD IS IN THE BAR (2026-12-11, the owner, of a screenshot of the bar
 * and the strip under it: "I am thinking of removing [Markets, Analysis,
 * Earnings week, Calendars] which is already there in left panel and putting
 * the board which is on bottom there, this will give us more real estate
 * too"). The bar carried four workspace tabs that the rail beside it lists as
 * well, and the symbols on the board had a 45px band of their own under it.
 * The tabs are gone and the board's chips sit where they were, so every page
 * has that band's height back.
 *
 * NOT ON A PHONE. A 375px bar holds the menu button, the mark and the theme
 * and nothing else; the tabs were already the drawer's there, and the strip
 * keeps its band under the bar as before. */

/** A redirect that keeps ?symbol= / ?accession=. A bare <Navigate> would drop
 * the query, so an old /chart?symbol=NVDA link would land on Analysis showing
 * the default company instead of the one that was linked. */
function RedirectKeepingQuery({ to }: { to: string }) {
  const { search } = useLocation()
  return <Navigate to={`${to}${search}`} replace />
}

function Shell({ userEmail }: { userEmail?: string | null }) {
  const { pathname } = useLocation()
  const [theme, toggleTheme] = useTheme()
  const phone = useNarrowViewport()

  // A PAGE SCROLL THAT IS UNDER WAY KEEPS THE WHEEL (2026-12-11, the owner:
  // "make it easier to navigate with mouse"). A board is several screens tall
  // and a chart on it takes the wheel for itself, so wheeling down a page
  // stalled the moment a chart slid under the pointer: the chart began to
  // zoom and the page stopped. The browser already has a rule for its own
  // scrolling boxes — a wheel gesture stays with the box it started in until
  // the wheel pauses or the pointer moves — and this gives the chart the same
  // one: while the page has scrolled within WHEEL_HOLD_MS and the pointer has
  // not moved since, a wheel is kept from the chart and the page goes on
  // scrolling. A wheel that starts at rest over a chart still zooms it, which
  // is the owner's standing choice (2026-09-10). The hold is renewed by the
  // wheel itself as well as by the scroll, so the tail of a flick that has
  // already reached the top of the page does not spill into the chart there.
  // Nothing here touches the pointer: a press right after a scroll lands.
  const scroller = useRef<HTMLElement>(null)
  useEffect(() => {
    const el = scroller.current
    if (!el) return
    const WHEEL_HOLD_MS = 500
    let held = -Infinity                       // when the page last moved, or last kept a wheel
    let at = { x: 0, y: 0 }, anchor = { x: 0, y: 0 }
    const onScroll = () => { held = performance.now(); anchor = at }
    // A scroll under a still pointer makes the browser send a move of its own,
    // at the same place, to refresh what is hovered: only real travel counts.
    const onMove = (e: PointerEvent) => {
      at = { x: e.clientX, y: e.clientY }
      if (Math.abs(at.x - anchor.x) + Math.abs(at.y - anchor.y) > 4) held = -Infinity
    }
    const onWheel = (e: WheelEvent) => {
      if (e.ctrlKey || e.metaKey) return       // a pinch, or the browser's own zoom
      if (performance.now() - held > WHEEL_HOLD_MS) return
      held = performance.now()
      e.stopPropagation()                      // never reaches the chart, so nothing cancels the scroll
    }
    el.addEventListener("scroll", onScroll, { passive: true })
    el.addEventListener("pointermove", onMove, { passive: true })
    el.addEventListener("wheel", onWheel, { capture: true, passive: true })
    return () => {
      el.removeEventListener("scroll", onScroll)
      el.removeEventListener("pointermove", onMove)
      el.removeEventListener("wheel", onWheel, { capture: true })
    }
  }, [])

  // Per-page document title
  useEffect(() => { document.title = TITLES[pathname] ?? "AlphaDesk" }, [pathname])

  // Fetch every page's code in the background, so a press never waits on
  // the network to show a page (#80).
  useEffect(() => { warmPages() }, [])

  return (
    // dvh, not vh: on a phone the browser chrome overlaps a 100vh box and the
    // strip at the bottom becomes unreachable; dvh tracks the visible height.
    <div className="flex h-dvh flex-col overflow-hidden bg-background text-foreground">
      {/* The 52px header. No max-width container anywhere in the shell: a
          data-dense terminal uses the full width of the display. Below the
          tablet width the info-only pieces yield — the tagline, the live
          badge and freshness are facts, not controls, and the controls are
          what must survive on a phone. */}
      <header className="chrome z-30 flex h-[52px] shrink-0 items-center gap-3 pl-3 sm:pl-4 lg:gap-5">
        <div className="flex shrink-0 items-center gap-2.5">
          {/* The phone's way to the views and baskets: the rail has no strip
              below 640px (2026-09-18), so this opens it as a drawer. */}
          <button type="button" aria-label="Open the menu"
                  onClick={() => window.dispatchEvent(new Event(OPEN_MENU_EVENT))}
                  className={btnCls({ variant: "ghost", size: "lg", icon: true }, "-ml-1 sm:hidden")}>
            <Menu className="h-[18px] w-[18px]" aria-hidden="true" />
          </button>
          {/* The mark and the wordmark go to PORTFOLIO (2026-09-21, the
              owner's call — Markets was asked for first and changed within
              the minute). NOT to "/", which is the landing page: that is
              where a signed-in reader least wants to be sent from inside
              the app. The whole lockup is the target, mark included.
              The wordmark shows on a phone too since 2026-09-18: the page
              tabs moved into the menu drawer there, which frees the room. */}
          <Link to="/portfolio" aria-label="AlphaDesk — go to Portfolio"
                className="flex items-center gap-2.5 rounded-xs hover:opacity-80">
            <span aria-hidden="true" className="h-[14px] w-[14px] rounded-xs bg-accent" />
            <span className="text-figure font-extrabold tracking-tight">ALPHADESK</span>
          </Link>
        </div>
        {/* No tagline (2026-09-18, the owner's call). "Research workspace — no
            order routing" and its divider sat here; the not-a-broker stance
            is stated on the Terms and About pages. */}
        {/* The board's chips, in the bar (not on a phone, see above). The
            strip draws itself as a band — a ground, a rule under it, its own
            insets — so those three are taken off it here and nothing else is
            touched: its chips, its "+" and its search are as they were.
            Inside the bar they take the bar's dark inks on their own (the bar
            is a token scope), and the marked chip keeps the 3px red rule the
            workspace tabs used to carry here. */}
        {phone ? <div className="min-w-0 flex-1" /> : (
          <div className="flex min-w-0 flex-1 items-center [&>div]:min-w-0 [&>div]:flex-1 [&>div]:border-b-0 [&>div]:bg-transparent [&>div]:px-0 [&>div]:py-0">
            <SymbolStrip />
          </div>
        )}
        <div className="flex h-full shrink-0 items-center gap-2 border-l-2 border-border pl-2.5 pr-2.5 sm:gap-3.5 sm:pl-4 sm:pr-4">
          {/* No "Live data" mark or news-age readout (2026-09-18, the owner's
              call before going live): the terminal is always live, and the
              news list dates its own stories. */}
          <AskHeaderButton />
          <button
            type="button"
            title="Find a page or a symbol"
            onClick={() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", metaKey: true }))}
            className={btnCls({ size: "lg" }, "gap-1.5 max-lg:hidden")}
          >
            <Search className="h-[13px] w-[13px]" aria-hidden="true" />
            Find
            <kbd className="rounded-xs border border-border px-1 text-label font-medium">⌘K</kbd>
          </button>
          {/* The theme switch, shaped like the strip's AI pill rather than a
              shouting caps chip: an icon that says the state, a quiet label. */}
          <button
            onClick={toggleTheme}
            aria-label="Cycle the colour theme"
            title={`Theme: ${theme === "dark" ? "dark" : theme === "light" ? "light" : "follows the system"} — click to change`}
            className={btnCls({ size: "lg" }, "gap-1.5")}
          >
            {theme === "dark" ? <Moon className="h-[13px] w-[13px]" aria-hidden="true" />
              : theme === "light" ? <Sun className="h-[13px] w-[13px]" aria-hidden="true" />
              : <Monitor className="h-[13px] w-[13px]" aria-hidden="true" />}
            <span className="hidden sm:inline">{theme === "dark" ? "Dark" : theme === "light" ? "Light" : "Auto"}</span>
          </button>
          {userEmail && (
            // The signed-in presence: an identity chip that opens the
            // Account page (where Sign out lives with the rest of "me").
            <NavLink
              to="/account"
              title={`Signed in as ${userEmail} — open your account`}
              className={({ isActive }) =>
                // No accent ring on the active state: the chip is identity,
                // not navigation emphasis — it stays quiet on every page.
                `flex h-[24px] max-w-[180px] shrink-0 items-center gap-1.5 rounded-sm border border-border px-2 text-label font-bold tracking-ticker ${
                  isActive ? "text-foreground" : "text-muted-foreground hover:text-foreground"
                }`
              }
            >
              <span aria-hidden="true"
                    className="flex h-[14px] w-[14px] shrink-0 items-center justify-center rounded-xs bg-info text-label font-bold uppercase text-background">
                {userEmail[0]}
              </span>
              <span className="hidden min-w-0 truncate normal-case sm:inline">{userEmail.split("@")[0]}</span>
            </NavLink>
          )}
        </div>
      </header>
      <CommandPalette />
      <AskDeskDrawer />
      {/* On a phone the symbol strip keeps its band under the bar: a static
          chip row that scopes the board. Everywhere else it is in the bar. */}
      {phone && <SymbolStrip />}
      {/* Nav rail and content are flex siblings. (A third column, the agent
          panel, was removed on 2026-09-17.) Since the soft-radius pass (2026-09-02) the rails FLOAT:
          rounded panels on the app ground with 10px gutters, instead of
          full-bleed surfaces fenced off by border rules — a border line has
          no corner to round; a floating panel does. */}
      <div className="flex min-h-0 flex-1 gap-1.5 p-1.5 sm:gap-2.5 sm:p-2.5">
      <Sidebar />
      {/* overscroll-x-contain is the backstop for the chart's horizontal pan:
          on macOS an unprevented horizontal wheel is the browser's back
          gesture, so a swipe that the chart does not claim would navigate away
          from the board instead of doing nothing. */}
      <main ref={scroller} className="min-h-0 flex-1 overflow-y-auto overscroll-x-contain">
        {/* Full height so a page that fills the viewport (the chart
            workspace) can; the boards are taller than it and scroll. */}
        <div className="h-full">
          <Suspense fallback={<div className="p-3 text-body text-muted-foreground">loading…</div>}>
            <Routes>
              <Route path="/" element={<Navigate to="/markets" replace />} />
              <Route path="/markets" element={<DashboardPage />} />
              <Route path="/radar" element={<RadarPage />} />
              <Route path="/catalysts" element={<CatalystsPage />} />
              <Route path="/sectors" element={<SectorsPage />} />
              <Route path="/analysis" element={<AnalysisPage />} />
              {/* Compare folded into Portfolio (2026-09-16): same board
                  chips, one page. Old links keep their symbols. */}
              <Route path="/compare" element={<RedirectKeepingQuery to="/portfolio" />} />
              <Route path="/profile" element={<CompanyPage />} />
              {/* The page was /company for a day; the name was wrong for
                  funds, trusts and everything else it covers. */}
              <Route path="/company" element={<RedirectKeepingQuery to="/profile" />} />
              <Route path="/news" element={<NewsPage />} />
              <Route path="/filings" element={<FilingsPage />} />
              <Route path="/posts" element={<PostsPage />} />
              <Route path="/portfolio" element={<PortfolioPage />} />
              <Route path="/earnings" element={<EarningsPage />} />
              <Route path="/calendars" element={<CalendarsPage />} />
              <Route path="/themes/:id" element={<ThemePage />} />
              <Route path="/views/:viewId" element={<CustomViewPage />} />
              <Route path="/options" element={<OptionsPage />} />
              <Route path="/terms" element={<TermsPage />} />
              <Route path="/privacy" element={<PrivacyPage />} />
              <Route path="/disclaimer" element={<DisclaimerPage />} />
              <Route path="/about" element={<AboutPage />} />
              <Route path="/account" element={<AccountPage />} />
              <Route path="/agent-access" element={<AgentAccessPage />} />
              {/* Old paths, kept as redirects so links and bookmarks still
                  land somewhere. /filings merged into Analysis and
                  carries its ?symbol= across; /research was only ever an ask
                  form. /ai was the in-app agent, removed 2026-09-17 — the
                  catch-all sends it to Markets. */}
              <Route path="/dashboard" element={<Navigate to="/markets" replace />} />
              <Route path="/screener" element={<Navigate to="/news" replace />} />
              <Route path="/chart" element={<ChartPage />} />
              <Route path="/filings" element={<RedirectKeepingQuery to="/analysis" />} />
              <Route path="/trade" element={<RedirectKeepingQuery to="/analysis" />} />
              <Route path="/research" element={<RedirectKeepingQuery to="/analysis" />} />
              <Route path="*" element={<Navigate to="/markets" replace />} />
            </Routes>
          </Suspense>
        </div>
      </main>
      </div>
      {/* The column descriptions on every table's headings. */}
      <HeaderTips />
    </div>
  )
}

/** The hosted-mode gate. One question at boot — does this instance require
 * a login, and do I have one? — then either the terminal or the login
 * screen. An open (self-hosted) instance never shows the gate at all, and
 * a session dying mid-use (the 401 event from lib/api) swaps back to the
 * login screen instead of leaving every panel erroring in place. */
/** Readable before sign-in: what AlphaDesk is, and what you agree to. */
const PUBLIC_PAGES = ["/terms", "/privacy", "/disclaimer", "/about"]

/** THE CHROME A PUBLIC PAGE HAD NONE OF (2026-09-26, the reader: "about page
 * doesnt look good if not signed in").
 *
 * Signed IN these pages render inside Shell and carry its header. Signed out
 * they were returned in a bare div: no wordmark, no navigation, and NO WAY
 * BACK — a reader arriving from the landing page's own About link reached a
 * wall of text in a black void with nothing to click. The page a stranger is
 * most likely to see first was the only one with no way out of it.
 *
 * The same ink bar the app uses (`.chrome`), so it reads as the same
 * product, and the mark returns to the landing page rather than into the
 * app, because there is no session to go into.
 */
function PublicHeader({ here }: { here: string }) {
  const pages: [string, string][] = [
    ["/about", "About"], ["/terms", "Terms"],
    ["/privacy", "Privacy"], ["/disclaimer", "Disclaimer"],
  ]
  return (
    <header className="chrome z-30 flex h-[52px] shrink-0 items-center gap-3 px-3 sm:px-4">
      <Link to="/" aria-label="AlphaDesk — back to the front page"
            className="flex shrink-0 items-center gap-2.5 rounded-xs hover:opacity-80">
        <span aria-hidden="true" className="h-[14px] w-[14px] rounded-xs bg-accent" />
        <span className="text-figure font-extrabold tracking-tight">ALPHADESK</span>
      </Link>
      <div className="min-w-0 flex-1" />
      {/* The siblings, so a reader who came for one can find the others
          without going back to the landing page to look. Hidden on a phone
          below the mark's own width; the current page is not a link. */}
      <nav className="hidden items-center gap-4 sm:flex">
        {pages.map(([to, label]) => (
          here === to
            ? <span key={to} aria-current="page" className="text-body font-semibold text-foreground">{label}</span>
            : <Link key={to} to={to} className="text-body font-semibold text-muted-foreground no-underline hover:text-foreground">{label}</Link>
        ))}
      </nav>
    </header>
  )
}


function Gate() {
  const { pathname } = useLocation()
  const [state, setState] = useState<"checking" | "open" | "login">("checking")
  const [email, setEmail] = useState<string | null>(null)
  const [tokenLogin, setTokenLogin] = useState(false)

  const check = useCallback(() => {
    api.authMe()
      .then(me => {
        // A reader who left an agent app's consent page to sign in goes
        // back to it (the server only ever names that page, once).
        if (me.user && me.next?.startsWith("/oauth/consent?")) {
          window.location.assign(me.next)
          return
        }
        setEmail(me.user?.email ?? null)
        setTokenLogin(!!me.token_login)
        setState(!me.auth_required || me.user ? "open" : "login")
      })
      .catch(() => setState("open"))   // an unreachable check must not lock out a dev server
  }, [])

  useEffect(() => { check() }, [check])
  useEffect(() => {
    const onExpired = () => setState("login")
    window.addEventListener("alphadesk:unauthorized", onExpired)
    return () => {
      window.removeEventListener("alphadesk:unauthorized", onExpired)
    }
  }, [check])

  if (state === "checking") return null
  // The landing page is the ROOT for everyone, and /welcome too (2026-09-18,
  // the owner's call): signed out it signs you in, signed in it leads into
  // the app. The app starts at /markets, where a sign-in lands.
  if (pathname === "/" || pathname === "/welcome") {
    return <LandingPage signedIn={!!email} tokenMode={tokenLogin}
                        onPasswordSignIn={state === "login" ? check : undefined} />
  }
  // Public pages: what the thing is, and what you agree to, are readable
  // before there is an account to read them with.
  if (state === "login" && PUBLIC_PAGES.includes(pathname)) {
    return (
      <div className="flex h-dvh flex-col overflow-hidden bg-background text-foreground">
        <PublicHeader here={pathname} />
        <Suspense fallback={null}>
          {pathname === "/about" ? <AboutPage />
            : pathname === "/privacy" ? <PrivacyPage />
            : pathname === "/disclaimer" ? <DisclaimerPage />
            : <TermsPage />}
        </Suspense>
      </div>
    )
  }
  // Signed out: the landing page IS the sign-in, a password form.
  if (state === "login") {
    return <LandingPage tokenMode={tokenLogin} onPasswordSignIn={check} />
  }
  return <Shell userEmail={email} />
}

export default function App() {
  return (
    <BrowserRouter>
      <Gate />
    </BrowserRouter>
  )
}
