import { useEffect, useRef, useState } from "react"
import { useLocation } from "react-router-dom"
import { useMutation } from "@tanstack/react-query"
import { Send, Sparkles, Trash2, X } from "lucide-react"
import { api, type AskDeskAnswer, type CompanyBriefSource } from "@/lib/api"
import { useBoardSymbols } from "@/lib/boardSymbols"
import { useUserKeys } from "@/lib/queries"
import { Btn, btnCls } from "@/components/terminal"

/** ASK ALPHADESK DRAWER (2026-12-13, the owner): fast, read-only Q&A drawer
 * accessible from any page via the header Ask button, ⌘J, or Find ⌘K. Answers
 * ad-hoc questions straight from live quotes, SEC filings, XBRL financials,
 * Form 4 insiders, options, consensus and news in ~3-5s. */

export const OPEN_ASK_EVENT = "alphadesk:open-ask"

export function openAskDesk(question?: string) {
  window.dispatchEvent(new CustomEvent(OPEN_ASK_EVENT, { detail: { question: question ?? "" } }))
}

interface Turn {
  id: number
  role: "user" | "assistant"
  content: string
  sources?: CompanyBriefSource[]
  followups?: string[]
  symbols?: string[]
  elapsedMs?: number
  model?: string
  error?: boolean
}

export function AskHeaderButton() {
  const { data: userKeys } = useUserKeys()
  if (!userKeys?.ai_enabled) return null
  return (
    <button
      type="button"
      title="Ask AlphaDesk a question about this stock or your board (⌘J)"
      onClick={() => openAskDesk()}
      className={btnCls({ size: "lg" }, "gap-1.5")}
    >
      <Sparkles className="h-[13px] w-[13px]" aria-hidden="true" />
      <span className="hidden sm:inline">Ask</span>
      <kbd className="hidden rounded-xs border border-border px-1 text-label font-medium lg:inline">⌘J</kbd>
    </button>
  )
}

export function AskDeskDrawer() {
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const { active, symbols: board } = useBoardSymbols()
  const { pathname } = useLocation()

  const [open, setOpen] = useState(false)
  const [deep, setDeep] = useState(false)
  const [input, setInput] = useState("")
  const [turns, setTurns] = useState<Turn[]>([])
  const inputRef = useRef<HTMLInputElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const seq = useRef(1)

  const askMut = useMutation({
    mutationFn: (vars: { question: string; history: { role: "user" | "assistant"; content: string }[]; deepMode: boolean }) =>
      api.askDesk({
        question: vars.question,
        symbol: active || null,
        board,
        page: pathname,
        history: vars.history,
        deep: vars.deepMode,
      }),
    onSuccess: (data: AskDeskAnswer) => {
      setTurns(prev => [
        ...prev,
        {
          id: ++seq.current,
          role: "assistant",
          content: data.answer,
          sources: data.sources,
          followups: data.followups,
          symbols: data.symbols,
          elapsedMs: data.elapsed_ms,
          model: data.model,
        },
      ])
    },
    onError: (err: unknown) => {
      setTurns(prev => [
        ...prev,
        {
          id: ++seq.current,
          role: "assistant",
          content: `Could not answer — ${String((err as Error)?.message ?? err)}`,
          error: true,
        },
      ])
    },
  })

  const submitQuestion = (rawQ: string) => {
    const q = rawQ.trim()
    if (!q || askMut.isPending) return
    const history = turns
      .filter(t => !t.error)
      .slice(-6)
      .map(t => ({ role: t.role, content: t.content }))
    setTurns(prev => [...prev, { id: ++seq.current, role: "user", content: q }])
    setInput("")
    askMut.mutate({ question: q, history, deepMode: deep })
  }

  useEffect(() => {
    const onOpen = (e: Event) => {
      if (!aiOn) return
      const q = (e as CustomEvent<{ question?: string }>).detail?.question?.trim() || ""
      setOpen(true)
      if (q) {
        // Submit on next tick so drawer mounts cleanly first
        setTimeout(() => submitQuestion(q), 30)
      }
    }
    const onKey = (e: KeyboardEvent) => {
      if (!aiOn) return
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "j") {
        e.preventDefault()
        setOpen(o => !o)
      } else if (e.key === "Escape") {
        setOpen(false)
      }
    }
    window.addEventListener(OPEN_ASK_EVENT, onOpen)
    window.addEventListener("keydown", onKey)
    return () => {
      window.removeEventListener(OPEN_ASK_EVENT, onOpen)
      window.removeEventListener("keydown", onKey)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [aiOn, active, board.join(","), pathname, deep, turns.length, askMut.isPending])

  useEffect(() => {
    if (open) setTimeout(() => inputRef.current?.focus(), 40)
  }, [open])

  useEffect(() => {
    const el = scrollRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [turns.length, askMut.isPending])

  if (!aiOn || !open) return null

  const starters = active
    ? [
        `Did ${active} insiders buy or sell recently?`,
        `What are ${active} options pricing for the next expiry?`,
        `Summarize ${active}'s latest revenue, margins and guidance`,
        board.length > 1 ? `Compare ${board[0]} and ${board[1]} revenue and margins` : "What is moving the market today?",
      ]
    : [
        "What is moving the market today?",
        "Which stocks on my board report earnings this week?",
        "Where are US Treasury yields today?",
      ]

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/25" onClick={() => setOpen(false)}>
      <aside
        role="dialog"
        aria-label="Ask AlphaDesk"
        onClick={e => e.stopPropagation()}
        className="pop-in flex h-full w-full max-w-[480px] flex-col border-l border-card-border bg-card shadow-card"
      >
        <div className="flex items-center justify-between gap-2 border-b border-card-rule px-3.5 py-2.5">
          <div className="flex min-w-0 items-center gap-2">
            <Sparkles className="h-[14px] w-[14px] shrink-0 text-accent-700" aria-hidden="true" />
            <div className="min-w-0">
              <div className="truncate text-body font-semibold text-foreground">Ask AlphaDesk</div>
              <div className="truncate text-caption text-muted-foreground">
                {active ? `Active: ${active}` : "Market-wide"}
                {board.length ? ` · Board: ${board.slice(0, 4).join(", ")}${board.length > 4 ? ` +${board.length - 4}` : ""}` : ""}
              </div>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              onClick={() => setDeep(d => !d)}
              title={deep ? "Deep mode (DeepSeek V4.1 Flash 1214 — reasoning on)" : "Fast mode (DeepSeek V4.1 Flash Fast — ~1-2s)"}
              className={btnCls({ size: "sm", active: deep })}
            >
              {deep ? "Deep" : "Fast"}
            </button>
            {turns.length > 0 && (
              <button
                type="button"
                aria-label="Clear conversation"
                title="Clear conversation"
                onClick={() => setTurns([])}
                className={btnCls({ icon: true, size: "sm" })}
              >
                <Trash2 className="h-[12px] w-[12px]" />
              </button>
            )}
            <button
              type="button"
              aria-label="Close Ask AlphaDesk"
              onClick={() => setOpen(false)}
              className={btnCls({ icon: true, size: "sm" })}
            >
              <X className="h-[13px] w-[13px]" />
            </button>
          </div>
        </div>

        <div ref={scrollRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3.5 text-body">
          {turns.length === 0 ? (
            <div className="space-y-3">
              <p className="text-body leading-[1.5] text-muted-foreground">
                Ask any factual question about the active stock, your board, SEC filings, Form 4 insiders, options chains, or earnings. Answers pull live from AlphaDesk&apos;s own data with citations — read-only, no investment advice.
              </p>
              <div className="space-y-1.5">
                <div className="text-caption font-semibold uppercase tracking-caps text-muted-foreground">
                  Try asking
                </div>
                {starters.map((s, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => submitQuestion(s)}
                    className="block w-full rounded border border-row-rule bg-panel/40 px-3 py-2 text-left text-body text-foreground hover:bg-panel/80"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            turns.map(t => (
              <div
                key={t.id}
                className={t.role === "user"
                  ? "ml-8 rounded-md bg-foreground/10 px-3 py-2 text-body text-foreground"
                  : "space-y-2 rounded-md border border-row-rule bg-panel/40 px-3 py-2.5 text-body"}
              >
                <div className={`whitespace-pre-wrap leading-[1.55] ${t.error ? "text-loss" : "text-foreground"}`}>
                  {t.content}
                </div>

                {t.sources && t.sources.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 border-t border-row-rule pt-2">
                    {t.sources.map(s => (
                      s.url ? (
                        <a
                          key={s.id}
                          href={s.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          title={s.title}
                          className="rounded border border-row-rule bg-card px-1.5 py-0.5 text-caption font-semibold text-accent-700 hover:underline"
                        >
                          [{s.id}] {s.label}
                        </a>
                      ) : (
                        <span
                          key={s.id}
                          title={s.title}
                          className="rounded border border-row-rule bg-card px-1.5 py-0.5 text-caption text-muted-foreground"
                        >
                          [{s.id}] {s.label}
                        </span>
                      )
                    ))}
                  </div>
                )}

                {t.elapsedMs != null && (
                  <div className="tnum text-caption text-muted-foreground">
                    {(t.elapsedMs / 1000).toFixed(1)}s{t.symbols?.length ? ` · ${t.symbols.join(", ")}` : ""} · factual summary, not advice
                  </div>
                )}

                {t.followups && t.followups.length > 0 && !askMut.isPending && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {t.followups.map((fu, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => submitQuestion(fu)}
                        className="rounded border border-border bg-card px-2 py-1 text-left text-caption text-muted-foreground hover:border-foreground/40 hover:text-foreground"
                      >
                        {fu}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))
          )}
          {askMut.isPending && (
            <div className="rounded-md border border-row-rule bg-panel/40 px-3 py-2.5 text-body text-muted-foreground">
              Pulling live AlphaDesk records and answering
            </div>
          )}
        </div>

        <form
          onSubmit={e => { e.preventDefault(); submitQuestion(input) }}
          className="flex items-center gap-2 border-t border-card-rule px-3 py-2.5"
        >
          <input
            ref={inputRef}
            value={input}
            onChange={e => setInput(e.target.value)}
            disabled={askMut.isPending}
            placeholder={active ? `Ask about ${active}, filings, insiders, options` : "Ask about any ticker, your board, or today's market"}
            aria-label="Ask AlphaDesk"
            className="h-[32px] min-w-0 flex-1 rounded border border-border bg-card px-2.5 text-body text-foreground outline-none placeholder:text-muted-foreground focus:border-foreground/50"
          />
          <Btn type="submit" size="lg" variant="strong" disabled={!input.trim() || askMut.isPending}>
            <Send className="h-[12px] w-[12px]" aria-hidden="true" />
            Ask
          </Btn>
        </form>
      </aside>
    </div>
  )
}
