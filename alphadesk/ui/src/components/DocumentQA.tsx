import { useEffect, useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { Send } from "lucide-react"
import { api, type DocumentQAPayload } from "@/lib/api"
import { useUserKeys } from "@/lib/queries"
import { Btn, fieldCls } from "@/components/terminal"

/** FOLLOW-UP Q&A SCOPED TO ONE OPEN DOCUMENT (2026-12-13, the owner).
 *
 * Shared across the News reader, Filings reader and Earnings transcript panel.
 * Renders only when `ai_enabled` is true. Answers strictly from the open
 * document and shows verified verbatim quotes under each answer. Resets cleanly
 * whenever `docKey` changes to a different document. */
export function DocumentQA({
  docKey,
  payload,
  placeholder,
  suggestions = [],
  className = "",
}: {
  /** Stable identifier for the current document; changing it clears turns. */
  docKey: string
  /** Target document fields sent alongside `question` and `history`. */
  payload: Omit<DocumentQAPayload, "question" | "history">
  placeholder: string
  suggestions?: string[]
  className?: string
}) {
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const [input, setInput] = useState("")
  const [turns, setTurns] = useState<{ q: string; a: string; quotes: string[] }[]>([])

  const ask = useMutation({
    mutationFn: (q: string) => api.askDocument({
      ...payload,
      question: q,
      history: turns.map(t => ({ q: t.q, a: t.a })),
    }),
    onSuccess: res => {
      setTurns(cur => [...cur, { q: res.question, a: res.answer, quotes: res.quotes }])
      setInput("")
    },
  })

  useEffect(() => {
    setTurns([])
    setInput("")
    ask.reset()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [docKey])

  if (!aiOn || !docKey) return null

  const submit = (q: string) => {
    const clean = q.trim()
    if (clean.length < 2 || ask.isPending) return
    ask.mutate(clean)
  }

  return (
    <div className={`rounded-md border border-card-border bg-panel/70 p-3 ${className}`}>
      <div className="mb-1.5 flex items-baseline justify-between gap-2 text-label text-muted-foreground">
        <span className="font-semibold text-foreground">Ask about this document</span>
        <span>AI Q&amp;A · grounded in this text only</span>
      </div>
      {turns.length > 0 && (
        <div className="mb-2.5 space-y-2.5">
          {turns.map((t, i) => (
            <div key={i} className="space-y-1 border-b border-row-rule pb-2 last:border-b-0 last:pb-0">
              <p className="text-caption font-semibold text-foreground">{t.q}</p>
              <p className="text-body leading-[1.5] text-foreground">{t.a}</p>
              {t.quotes.length > 0 && (
                <ul className="space-y-0.5 pl-2.5 text-label text-muted-foreground">
                  {t.quotes.map((q, j) => (
                    <li key={j} className="border-l-2 border-card-rule pl-2 leading-[1.4]">“{q}”</li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      )}
      {suggestions.length > 0 && turns.length === 0 && (
        <div className="mb-2 flex flex-wrap gap-1.5">
          {suggestions.map(s => (
            <button
              key={s}
              type="button"
              disabled={ask.isPending}
              onClick={() => submit(s)}
              className="rounded-sm border border-border bg-card px-2 py-0.5 text-label text-muted-foreground hover:border-foreground/40 hover:text-foreground disabled:opacity-50"
            >
              {s}
            </button>
          ))}
        </div>
      )}
      <form
        className="flex items-center gap-1.5"
        onSubmit={e => { e.preventDefault(); submit(input) }}
      >
        <input
          value={input}
          onChange={e => setInput(e.target.value)}
          placeholder={placeholder}
          aria-label={placeholder}
          disabled={ask.isPending}
          className={`${fieldCls} h-[28px] min-w-0 flex-1 text-caption`}
        />
        <Btn type="submit" size="lg" variant="strong" disabled={ask.isPending || input.trim().length < 2}>
          <Send className="h-[11px] w-[11px]" aria-hidden="true" />
          {ask.isPending ? "Answering" : "Ask"}
        </Btn>
      </form>
      {ask.isError && (
        <p className="mt-1.5 text-caption text-loss">
          Could not answer — {String((ask.error as Error)?.message ?? ask.error)}
        </p>
      )}
    </div>
  )
}
