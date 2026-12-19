"""AlphaDesk entrypoint.

  python -m alphadesk.main dashboard      # the terminal (API + SPA)
  python -m alphadesk.main mcp            # expose the same data to agents
  python -m alphadesk.main backfill --hours 168
  python -m alphadesk.main earnings       # refresh the calendar, show it

AlphaDesk is a CONSUMPTION terminal: it fetches, reads and presents market
information. It does not trade, hold positions, or score decisions — the
execution and measurement layers (entry booking, tiered exits, forward
grading vs SPY, backtests) were removed on 2026-08-18. Recover them from git
if that direction ever returns.
"""

import argparse
import asyncio
import time
import logging
import math
import sys


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname).1s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _web_server():
    import uvicorn

    from alphadesk.app.dashboard import app as dashboard_app
    from alphadesk.config import env_value

    return uvicorn.Server(uvicorn.Config(
        dashboard_app,
        host=env_value("DASHBOARD_HOST", "127.0.0.1"),  # a container sets 0.0.0.0
        port=int(env_value("DASHBOARD_PORT", "8000")),
        log_level="warning",
        # Graceful shutdown must have a DEADLINE here. The default waits for
        # every in-flight request to finish — and this app's SSE endpoints
        # are deliberately infinite requests, so one open browser tab made
        # every stop wait forever and every deploy eat systemd's 90-second
        # SIGKILL timeout. Five seconds drains anything real; the streams are
        # then cancelled, which their clients already treat as a reconnect.
        timeout_graceful_shutdown=5,
    ))


async def _serve() -> None:
    """The keyless EDGAR release loop, the per-user news loop, the daily
    earnings forecast capture, and the web server. Every market figure a
    panel shows is fetched on the request path from the signed-in user's own
    vendors; the forecast capture is the one keyed call made without a
    request, once a day per active reader, stored as theirs."""

    async def _edgar_releases_loop():
        """Results releases from SEC EDGAR, keyless public data (2026-09-13).
        Every fifteen minutes from 06:00 ET to midnight on a weekday, the
        day's 8-Ks with Item 2.02 are stamped with EDGAR's acceptance
        instant; before noon the previous weekday is checked again (an
        after-close release accepted the next morning). A week is
        backfilled once at start. Each user's calendar joins this table to
        the reports their own vendors list. No vendor key is used here — a
        loop has no user, so it may only read public government data."""
        from alphadesk.config import now_et
        from alphadesk.ingest import edgar_releases
        from alphadesk.ingest.earnings import previous_weekday
        loop = asyncio.get_running_loop()
        log = logging.getLogger("alphadesk.edgar_releases")
        try:
            await loop.run_in_executor(None, lambda: edgar_releases.backfill(7))
        except Exception as exc:
            log.error("EDGAR release backfill error: %s", exc)
        while True:
            now = now_et()
            if now.weekday() < 5 and now.hour >= 6:
                today = now.date().isoformat()
                try:
                    await loop.run_in_executor(None, lambda: edgar_releases.refresh_day(today))
                    if now.hour < 12:
                        await loop.run_in_executor(None, lambda: edgar_releases.refresh_day(previous_weekday(today)))
                except Exception as exc:
                    log.error("EDGAR release refresh error: %s", exc)
            from alphadesk.app import scheduler
            scheduler.beat()
            await asyncio.sleep(15 * 60)

    async def _news_loop():
        """Background news ingest for each active user with their own news
        key: poll their feeds since their last cycle (first run:
        NEWS_LOOKBACK_HOURS) and persist the articles as theirs.

        No model runs here or anywhere else in the app (2026-09-17):
        /api/screener is a plain database read."""
        from datetime import timedelta

        from alphadesk.config import (NEWS_LOOKBACK_HOURS, NEWS_REFRESH_MINUTES,
                                      NEWS_USER_ACTIVE_HOURS, now_et)
        from alphadesk.ingest import news
        from alphadesk.ledger import store
        loop = asyncio.get_running_loop()
        log = logging.getLogger("alphadesk.news")
        # Per-reader poll cursors, in memory: a reader ABSENT from this dict
        # (fresh key, or a return after the process restarted) backfills from
        # the full lookback window on their first cycle — that is the
        # "window backfills on arrival" behavior, and it costs little because
        # enrichment_cache already holds most of what the backfill re-fetches.
        user_last: dict[str, object] = {}
        # Readers whose known past gaps were checked since this start
        # (news.fill_past_gaps, 2026-11-26).
        past_checked: set[str] = set()
        # Vendor data past its use is deleted hourly (store.prune_vendor_data,
        # 2026-09-18): only a database write, no vendor call. The first cycle
        # prunes at once: the monotonic clock counts from the machine's boot,
        # so starting this at 0 skipped the first hour on a fresh container.
        last_prune = float("-inf")
        while True:
            if time.monotonic() - last_prune >= 3600:
                last_prune = time.monotonic()
                try:
                    pruned = await loop.run_in_executor(None, store.prune_vendor_data)
                    if any(pruned.values()):
                        log.info("pruned vendor data: %s", {k: v for k, v in pruned.items() if v})
                except Exception as exc:
                    log.warning("vendor-data prune failed: %s", exc)
            # Every ACTIVE user with their own news key — each on their own
            # key, each failure their own (poll_user logs and returns 0).
            # There is no server feed (2026-09-13).
            try:
                active = await loop.run_in_executor(
                    None, store.news_poll_users, NEWS_USER_ACTIVE_HOURS)
                # The real-time leg: each active reader's own Benzinga socket
                # is held open here, with no browser tab (2026-09-17). Held
                # only while a tab subscribed, a reader away from the terminal
                # saw a story no sooner than the next cycle below; over the
                # socket it lands in seconds. Idempotent — this revives a
                # dropped connection and releases readers gone inactive.
                try:
                    from alphadesk.ingest import stream as streams
                    held, gone = await loop.run_in_executor(None, streams.hold_news_for, active)
                    if gone:
                        log.info("news stream: holding %d reader(s), released %d", held, gone)
                except Exception as exc:
                    log.warning("news stream holds: %s", exc)
                for uid in active:
                    # After a restart the cursor is read from the store (the
                    # keys' last-used stamp), so a deploy does not forget it.
                    u_since = (user_last.get(uid)
                               or await loop.run_in_executor(None, news.resume_point, uid, now_et())
                               or (now_et() - timedelta(hours=NEWS_LOOKBACK_HOURS)))
                    # A reader back after days away: the poll below asks for
                    # the newest stories only, so walk the days in between
                    # first (news.fill_gap; nothing was stored for 16-18
                    # November 2026 without it).
                    if news.gap_days(u_since, now_et()):
                        await loop.run_in_executor(None, news.fill_gap, uid, u_since, now_et())
                    if uid not in past_checked:
                        past_checked.add(uid)
                        await loop.run_in_executor(None, news.fill_past_gaps, uid)
                    asked_at = now_et()
                    un = await loop.run_in_executor(None, news.poll_user, uid, u_since)
                    # The cursor moves on only when the feeds answered: after a
                    # rejected key or an outage the next poll still reaches back
                    # over what was missed (2026-10-03).
                    if not news.has_feed_problem(uid):
                        user_last[uid] = asked_at
                    if un:
                        log.info("Ingested %d articles for reader %s", un, uid[:8])
                    # A few board symbols a cycle get their stored stories'
                    # tickers repaired, once each (news.repair_board_tickers).
                    try:
                        await loop.run_in_executor(None, news.repair_board_tickers, uid)
                    except Exception as exc:
                        log.warning("ticker repair for reader %s: %s", uid[:8], exc)
                for gone in set(user_last) - set(active):
                    user_last.pop(gone, None)   # inactive readers restart from lookback on return
            except Exception as exc:
                log.error("per-user news cycle error: %s", exc)
            from alphadesk.app import scheduler
            scheduler.beat()
            await asyncio.sleep(NEWS_REFRESH_MINUTES * 60)

    async def _forecast_loop():
        """The earnings forecast log's daily capture (2026-09-14): from
        FORECAST_CAPTURE_HOUR_ET, once a day, each reader seen within
        FORECAST_USER_ACTIVE_HOURS who has a calendar vendor gets their
        vendors' upcoming reports recorded — under their identity, on their
        keys, stored as theirs. A reader whose calendar was already captured
        today (by opening it) is skipped, so a restart never doubles a day."""
        from alphadesk.config import FORECAST_CAPTURE_HOUR_ET, FORECAST_USER_ACTIVE_HOURS, now_et
        from alphadesk.ingest import earnings_calendar
        from alphadesk.ledger import store
        loop = asyncio.get_running_loop()
        log = logging.getLogger("alphadesk.forecasts")
        done: dict[str, str] = {}
        while True:
            now = now_et()
            today = now.date().isoformat()
            if now.hour >= FORECAST_CAPTURE_HOUR_ET:
                try:
                    users = await loop.run_in_executor(None, store.forecast_capture_users, FORECAST_USER_ACTIVE_HOURS)
                    for uid in users:
                        if done.get(uid) == today:
                            continue
                        days = await loop.run_in_executor(None, store.forecast_capture_days, uid)
                        if any(today in d for d in days.values()):
                            done[uid] = today
                            continue
                        try:
                            counts = await loop.run_in_executor(None, earnings_calendar.capture_daily, uid)
                            if counts:
                                log.info("earnings forecasts for reader %s: %s", uid[:8], counts)
                        except Exception as exc:
                            log.warning("earnings forecasts failed for reader %s: %s", uid[:8], exc)
                        done[uid] = today
                except Exception as exc:
                    log.error("earnings forecast cycle error: %s", exc)
            from alphadesk.app import scheduler
            scheduler.beat()
            await asyncio.sleep(30 * 60)

    async def _scrape_loop():
        """The scraped pages, kept fresh in the shared store (2026-09-25,
        #71, ingest/scrape_loop.py). Only for a source somebody switched on,
        and stoppable with ALPHADESK_SCRAPE_LOOP=off.

        ON ITS OWN THREAD, not the default executor: a cold first cycle
        measured 55 seconds (21 calendar days behind the scraper's 0.4s
        pacing gate), and the default executor is shared with work that
        serves requests. Background work must never take a thread a reader
        is waiting on — the same rule the embedding worker learned the hard
        way (semantic.py, 2026-09-19)."""
        from concurrent.futures import ThreadPoolExecutor

        from alphadesk.ingest import scrape_loop
        loop = asyncio.get_running_loop()
        log = logging.getLogger("alphadesk.scrape")
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scrape-loop")
        # Minus infinity, not 0: the monotonic clock counts from the
        # machine's boot, so 0 would skip the first interval on a fresh
        # container (#264).
        last: dict[str, float] = {}
        edgar_last = float("-inf")
        while True:
            if scrape_loop.switched_on():
                try:
                    done = await loop.run_in_executor(pool, scrape_loop.cycle, last)
                    if done:
                        log.info("scraped: %s", done)
                except Exception as exc:
                    log.warning("scrape cycle failed: %s", exc)
            # Refresh public SEC EDGAR 8-K / 6-K / Schedule 13D/G Atom feeds
            # every 30s (gzipped ~62 ms each) while at least one reader is
            # active, pushing new accessions to open tabs over SSE.
            now_m = time.monotonic()
            if now_m - edgar_last >= scrape_loop.EDGAR_EVERY_S and scrape_loop._anyone_active():
                edgar_last = now_m
                try:
                    await loop.run_in_executor(pool, scrape_loop.refresh_edgar_feed)
                except Exception as exc:
                    log.debug("edgar live feed refresh failed: %s", exc)
            await asyncio.sleep(15)

    async def _news_watch_loop():
        """The scraped news sources, asked about each reader's watch list
        (2026-12-11, ingest/news_watch.py): the board, the day's movers and
        the halts. Only for a reader who switched one on, a bounded number of
        asks a pass, and stoppable with ALPHADESK_NEWS_WATCH=off. On its own
        thread for the scrape loop's reason: it waits on other people's sites,
        and background work never takes a thread a reader is waiting on."""
        from concurrent.futures import ThreadPoolExecutor

        from alphadesk.ingest import news_watch
        loop = asyncio.get_running_loop()
        log = logging.getLogger("alphadesk.newswatch")
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="news-watch")
        while True:
            if news_watch.switched_on():
                try:
                    done = await loop.run_in_executor(pool, news_watch.cycle)
                    if done:
                        log.info("watch list stories stored: %s", done)
                except Exception as exc:
                    log.warning("watch pass failed: %s", exc)
            await asyncio.sleep(60)

    # The web server is the FOREGROUND task and the ingest loops are
    # background tasks — not one gather over all three. Uvicorn installs the
    # SIGINT/SIGTERM handlers and its serve() returns once it has drained;
    # gathered alongside two deliberately infinite loops, that return was
    # simply absorbed: the process stayed up until systemd's stop timeout
    # SIGKILLed it, ~90 seconds of downtime on every single deploy.
    # Search by meaning: the model loads and stored stories are embedded on a
    # background thread; search is words-only until it is ready.
    from alphadesk import semantic
    semantic.start_worker()
    # An owner's panels, replayed in the background so they open warm
    # (alphadesk/prewarm.py) — first pass right after start-up.
    from alphadesk import prewarm
    prewarm.start()
    # Every finished session's close is recorded for good (ingest/closes.py).
    if prewarm.enabled():
        from alphadesk.ingest import closes
        closes.start()
    ingest_tasks = [asyncio.create_task(_edgar_releases_loop()),
                    asyncio.create_task(_news_loop()),
                    asyncio.create_task(_forecast_loop()),
                    asyncio.create_task(_scrape_loop()),
                    asyncio.create_task(_news_watch_loop())]
    try:
        await _web_server().serve()
    finally:
        # HARD DEADLINE on shutdown, including interpreter teardown itself.
        # Cancelling a task does not kill the executor THREAD running its
        # blocking call, and the runtime's cleanup joins those threads before
        # exiting — a mid-flight enrichment call (LLM timeout: 60s) kept the
        # "stopped" process alive for another minute, measured on the VM. The
        # timer is a daemon thread: a clean exit ignores it; a wedged
        # teardown gets cut short with the same effect systemd's SIGKILL
        # had, minus the 90-second wait. Everything the process manages is
        # already closed by the cleanup below before the timer can fire.
        import os
        import threading
        failsafe = threading.Timer(15.0, lambda: os._exit(0))
        failsafe.daemon = True
        failsafe.start()
        for t in ingest_tasks:
            t.cancel()
        await asyncio.gather(*ingest_tasks, return_exceptions=True)
        # Close the equity websocket properly: the account's single
        # connection slot is released by a real close frame, where an
        # OS-dropped socket leaves the next process fighting a ghost for it.
        from alphadesk.ingest import stream as market_streams
        await asyncio.get_running_loop().run_in_executor(None, market_streams.shutdown_all)


def main() -> None:
    _setup_logging()
    parser = argparse.ArgumentParser(prog="alphadesk")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("dashboard", help="run the terminal")
    sub.add_parser("hash-password", help="make a hash for ALPHADESK_LOGIN_PASSWORD_HASH (asks for the password)")
    p_init = sub.add_parser("init", help="first-time setup for one person: vault key, SEC contact, no sign-in")
    p_init.add_argument("--email", required=True,
                        help="your real contact email; the SEC asks for one in every request")
    p_init.add_argument("--quiet", action="store_true", help="print nothing when already set up")
    p_init.add_argument("--like-cloud", action="store_true",
                        help="the settings the live server runs on: Postgres and a login (asks for a password) instead of no sign-in")
    p_init.add_argument("--login", help="the login email (default: --email); with --like-cloud")
    p_init.add_argument("--password-hash", help="a hash from `hash-password`, to skip the password prompt; with --like-cloud")
    p_init.add_argument("--database-url", help="a postgresql:// URL (default with --like-cloud: postgresql://localhost:5432/alphadesk)")
    p_back = sub.add_parser("backfill")
    p_back.add_argument("--hours", type=float, default=72)
    sub.add_parser("earnings", help="stamp today's EDGAR results releases and list the last three days")
    p_use = sub.add_parser("agent-usage", help="what agents asked the data layer, how it went, and what they said of it")
    p_use.add_argument("--days", type=int, default=30)
    p_aud = sub.add_parser("ai-audit", help="inspect AI verification verdicts and logged problems")
    p_aud.add_argument("--verdict", choices=["pass", "warn", "fail"], default=None)
    p_aud.add_argument("--limit", type=int, default=40)
    p_acc = sub.add_parser("calendar-accuracy", help="score the local account's calendar vendors against EDGAR release days")
    p_acc.add_argument("--days", type=int, default=30)
    p_mcp = sub.add_parser("mcp", help="serve the terminal's data to agents over MCP")
    p_mcp.add_argument("--http", action="store_true",
                       help="streamable HTTP instead of stdio")
    p_keys = sub.add_parser("keys", help="development: seal vendor keys from the environment into the local account")
    p_keys.add_argument("action", choices=["import-env", "decrypt", "import-file"],
                        help="import-env: seal .env keys; decrypt FILE: print an exported keys file;"
                             " import-file FILE: seal an exported keys file into the local account")
    p_keys.add_argument("file", nargs="?", help="the exported keys file (decrypt, import-file)")
    args = parser.parse_args()
    if args.cmd == "keys" and args.action in ("decrypt", "import-file"):
        # An export made on the Account page (2026-10-02), opened with the
        # passphrase it was sealed under — the way keys leave one AlphaDesk
        # and enter another without being retyped.
        if not args.file:
            parser.error(f"keys {args.action} needs the keys file")
        from alphadesk.ledger import keyexport
        sys.exit(keyexport.run_cli(args.action, args.file))

    if args.cmd == "hash-password":
        import getpass
        from alphadesk.app import auth as _a
        pw = getpass.getpass("password: ")
        if len(pw) < _a.LOGIN_PASSWORD_MIN:
            sys.exit(f"use at least {_a.LOGIN_PASSWORD_MIN} characters")
        if pw != getpass.getpass("again: "):
            sys.exit("the two entries do not match")
        print(_a.hash_password(pw))
        sys.exit(0)

    if args.cmd == "init":
        from alphadesk.setup_local import run_init
        pw_hash = args.password_hash
        if args.like_cloud and not pw_hash:
            import getpass

            from alphadesk.app import auth as _a
            pw = getpass.getpass("a password for your login (12+ characters): ")
            if len(pw) < _a.LOGIN_PASSWORD_MIN:
                sys.exit(f"use at least {_a.LOGIN_PASSWORD_MIN} characters")
            if pw != getpass.getpass("again: "):
                sys.exit("the two entries do not match")
            pw_hash = _a.hash_password(pw)
        sys.exit(run_init(args.email, args.quiet, like_cloud=args.like_cloud, login_email=args.login,
                          password_hash=pw_hash, database_url=args.database_url))

    if args.cmd == "dashboard":
        # Importing config is what loads .env; without it this line reported
        # the DEFAULT port while the server bound the configured one, and a
        # self-hoster on another port followed a link to nothing (2026-09-19).
        import alphadesk.config  # noqa: F401
        log = logging.getLogger("alphadesk")
        from alphadesk.config import env_value
        from alphadesk.app import auth as _auth
        problem = _auth.access_token_problem() or _auth.login_problem()
        if problem:
            sys.exit(problem)
        if _auth.login_email():
            from alphadesk.ledger import store as _login_store
            _login_store.init()
            logging.getLogger("alphadesk").info(
                "login from the settings for %s: %s", _auth.login_email(), _auth.apply_login_from_settings())
            from alphadesk.ledger import purge as _purge
            if _auth.auth_required():                # with sign-in off the account in use is the local one
                _purge.run_at_start(_auth.login_email())
        if not _auth.auth_required():
            # An instance acting as one existing account (ALPHADESK_LOCAL_USER_
            # EMAIL) must name one that is there, or every request would fail.
            from alphadesk.ledger import store as _store
            _store.init()
            try:
                _store.ensure_local_user()
            except RuntimeError as exc:
                sys.exit(str(exc))
        from alphadesk.ledger import envkeys as _envkeys
        _envkeys.load_at_start()
        host = env_value("DASHBOARD_HOST", "127.0.0.1")
        if not _auth.auth_required() and not _auth.access_token() and host not in ("127.0.0.1", "localhost", "::1"):
            log.warning("sign-in is off and the server listens on %s: anyone who can reach it can use it "
                        "and read your connected vendors. Set ALPHADESK_ACCESS_TOKEN, or listen on 127.0.0.1.", host)
        log.info("Terminal on http://%s:%s",
                 env_value("DASHBOARD_HOST", "127.0.0.1"),
                 env_value("DASHBOARD_PORT", "8000"))
        asyncio.run(_serve())
    elif args.cmd == "backfill":
        from alphadesk.ingest import edgar_releases
        from alphadesk.ledger import store
        store.init()
        n = edgar_releases.backfill(days=max(1, math.ceil(args.hours / 24)))
        print(f"EDGAR results releases stamped: {n}")
    elif args.cmd == "mcp":
        # stdio is the transport most clients use, and it carries the protocol
        # on stdout — so logging must NOT go there or it corrupts the stream.
        if not args.http:
            logging.getLogger().handlers.clear()
            logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
        from alphadesk.mcp_server import serve
        serve(http=args.http)
        return
    elif args.cmd == "keys":
        # The server never reads a vendor key from its environment at request
        # time (2026-09-13); this seals the ones kept in the settings into the
        # open instance's local account (the same load the server makes at
        # start, ledger/envkeys.py), so the board runs on them exactly as it
        # does on a key typed in by hand.
        from alphadesk.ledger import envkeys, store
        store.init()
        done = envkeys.load(store.ensure_local_user())
        names = done["sealed"] + done["current"]
        print(f"sealed into the local account: {', '.join(names) or 'nothing (no vendor keys in the environment)'}")
    elif args.cmd == "agent-usage":
        from alphadesk import agent_log
        from alphadesk.ledger import store
        store.init()
        r = agent_log.report(args.days)
        print(f"last {r['days']} days: {r['calls']} calls in {r['tasks']} tasks")
        print(f"{'tool':24} {'calls':>6} {'ok%':>5} {'empty%':>7} {'part%':>6} {'err%':>5} {'p50ms':>6} {'p95ms':>6}  feedback")
        for t in r["tools"]:
            fb = t["feedback"]
            print(f"{t['tool']:24} {t['calls']:>6} {t['answered_pct']:>5} {t['empty_pct']:>7} {t['incomplete_pct']:>6} "
                  f"{t['error_pct']:>5} {t['p50_ms'] or '':>6} {t['p95_ms'] or '':>6}  "
                  + (f"{fb['useful']}/{fb['n']} useful" if fb else "") + (f"  errors: {t['error_kinds']}" if t["error_kinds"] else ""))
        print("never called:", ", ".join(r["never_called"]) or "none")
        print("struggling (30%+ empty, partial or failed):", ", ".join(r["worst"]) or "none")
        print("slow (p95 over 3s):", ", ".join(r["slowest"]) or "none")
        for c in r.get("slowest_calls", [])[:10]:
            print(f"slowest call {c['ms']:>7} ms  {c['at'][:19]}  {c['tool']}  {c['args'][:80]}")
        for c in r["repeated_chains"]:
            print(f"repeated chain x{c['times']}: {c['chain']}")
        for m in r["feedback"]["missing"]:
            print(f"agent was missing ({m['tool'] or 'general'}): {m['missing']}")
        sys.exit(0)
    elif args.cmd == "ai-audit":
        from alphadesk.ledger import store
        store.init()
        uid = store.ensure_local_user()
        rep = store.list_ai_audits(uid, verdict=args.verdict, limit=args.limit)
        c = rep["counts"]
        print(f"AI audit log: {c['total']} total · {c['pass']} pass · {c['warn']} warn · {c['fail']} fail")
        for row in rep["rows"]:
            print(f"  [{row['verdict'].upper():4}] {row['created_at'][:19]}  {row['symbol']:6}  {row['kind']:16}  {row['writer_model']} -> {row['auditor_model']}")
            for iss in row["issues"]:
                print(f"         - ({iss.get('severity','?')}/{iss.get('category','?')}) {iss.get('detail','')}")
        sys.exit(0)

    elif args.cmd == "calendar-accuracy":
        from alphadesk.ingest import calendar_accuracy
        from alphadesk.ledger import store
        store.init()
        rep = calendar_accuracy.report(store.ensure_local_user(), args.days)
        print(f"releases {rep['start']}..{rep['end']} with a same-day clock: {rep['releases']}"
              f" · captures since {rep['captures_since'] or 'never'}")
        if not rep["vendors"]:
            print("no captures yet — open the earnings calendar; each day it is built is recorded")
        for vendor, by_h in sorted(rep["vendors"].items()):
            for h, m in by_h.items():
                if not m["counted"]:
                    print(f"  {vendor:9} {h}d ahead: no capture that early yet")
                    continue
                n = m["counted"]
                print(f"  {vendor:9} {h}d ahead: {n} releases · listed {m['listed']} · date exact {m['date_exact']}"
                      f" ({100 * m['date_exact'] // n}%) · within a day {m['date_within_1']}"
                      f" · session named {m['session_named']}, right {m['session_right']}")
    elif args.cmd == "earnings":
        from datetime import date, timedelta
        from alphadesk.ingest import edgar_releases
        from alphadesk.ledger import store
        store.init()
        today = date.today()
        print(f"stamped today: {edgar_releases.refresh_day(today.isoformat())}")
        rows = store.releases_between((today - timedelta(days=3)).isoformat(), today.isoformat())
        print(f"\n=== results 8-Ks on EDGAR, last 3 days ({len(rows)}) ===")
        for r in rows[-40:]:
            print(f"  {r['file_date']}  {(r['accepted_at'] or '')[11:16]:5}  {r['symbol']:6}  {r['company'] or ''}")
    sys.exit(0)


if __name__ == "__main__":
    main()
