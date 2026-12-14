import { useEffect, useMemo, useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { QueryFailure } from "@/components/KeyPrompt"
import { Link } from "react-router-dom"
import { ExternalLink, Sparkles } from "lucide-react"
import { api, type TranscriptTakeaways } from "@/lib/api"
import { useTranscript, useTranscripts, useUserKeys } from "@/lib/queries"
import { Btn, Empty, fieldCls, Widget } from "@/components/terminal"
import { DocumentQA } from "@/components/DocumentQA"

/** What the company said about a quarter, as a document.
 *
 * A transcript is the recorded call, and only a vendor that records calls
 * has one — so without a keyed vendor this panel shows NO document, only
 * which keys would fill it (the reader's call, 2026-09-12: "if no source
 * exists, don't show gibberish"). The results press release the company
 * filed on EDGAR is still one click away as a link, but its extracted text
 * — forty thousand characters of statements and tables — is not drawn as
 * if it were a transcript. A reader who keys a vendor on the Account page
 * sees calls here, for their session.
 *
 * The guidance extraction that once sat here went with the in-app model
 * (2026-09-17). What remains is the document itself, which was always the
 * point: a reader (or their own agent, through the transcript tools) reads
 * the company's words rather than a summary of them. */
export function EarningsTranscriptPanel({ symbol, span = 6, scroll }: { symbol: string; span?: number; scroll?: number | string }) {
  const list = useTranscripts(symbol)
  const { data: userKeys } = useUserKeys()
  const aiOn = Boolean(userKeys?.ai_enabled)
  const rows = useMemo(() => list.data?.transcripts ?? [], [list.data])
  const [picked, setPicked] = useState<string | null>(null)
  const [notes, setNotes] = useState<Record<string, TranscriptTakeaways>>({})
  // Newest document opens by itself; a pick sticks until the symbol changes.
  useEffect(() => { setPicked(null) }, [symbol])
  const id = picked ?? rows[0]?.id ?? null
  const doc = useTranscript(symbol, id)
  const take = useMutation({
    mutationFn: (docId: string) => api.transcriptTakeaways(symbol, docId),
    onSuccess: (res, docId) => setNotes(cur => ({ ...cur, [`${symbol}:${docId}`]: res })),
  })
  useEffect(() => {
    take.reset()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbol, id])
  const kind = list.data?.kind
  // THE LIST CAN HOLD BOTH KINDS (2026-09-28): a results release from EDGAR
  // and a recorded call the reader's news feed published are different
  // documents about the same quarter.
  const fromNews = rows.filter(r => r.from === "news").length
  // No keyed vendor AND no call to show: only then is the pitch the right
  // thing to draw. `provider === "edgar"` alone used to decide it, so a reader
  // whose own news feed had published the call was shown a page asking them to
  // buy one — the same fault as a key prompt for a source already connected.
  const unkeyed = !!list.data && list.data.provider === "edgar" && fromNews === 0
  // EDGAR GIVES RELEASES, NOT RECORDED CALLS, so the subtitle must not say
  // "recorded call · edgar" — which is what the vendor branch produced once a
  // news-sourced call made `unkeyed` false.
  const base = !list.data ? "" : list.data.provider === "edgar" ? "SEC releases" : `recorded call · ${list.data.provider}`
  const calls = fromNews ? `${fromNews} call${fromNews === 1 ? "" : "s"} from your news feed` : ""
  const subtitle = !list.data ? "loading…"
    : unkeyed ? "no transcript source keyed"
    : [base, calls].filter(Boolean).join(" · ")
  const release = unkeyed ? rows[0] : undefined
  const activeKey = id ? `${symbol}:${id}` : ""
  const activeNote = activeKey ? notes[activeKey] : undefined
  const renderTakeaways = (t: TranscriptTakeaways) => (
    <div className="mt-3 rounded-md border border-card-border bg-panel p-3.5 text-body">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2 text-caption text-muted-foreground">
        <span className="font-semibold text-foreground">Key takeaways</span>
        <span>AI summary · hover any bullet for its verbatim quote</span>
      </div>
      <p className="text-body leading-[1.55] text-foreground">{t.plain_english}</p>
      {([
        ["Guidance", t.guidance],
        ["Drivers", t.drivers],
        ["Risks & headwinds", t.risks],
        ["Q&A highlights", t.qa_highlights],
      ] as [string, { item: string; quote: string }[]][]).map(([heading, items]) => items.length > 0 ? (
        <div key={heading} className="mt-3 border-t border-row-rule pt-2.5">
          <div className="mb-1.5 text-caption font-semibold text-muted-foreground">{heading}</div>
          <ul className="list-disc space-y-1.5 pl-4 text-body leading-[1.5] text-foreground">
            {items.map((row, idx) => (
              <li key={idx} title={`Verbatim in document: “${row.quote}”`}>{row.item}</li>
            ))}
          </ul>
        </div>
      ) : null)}
    </div>
  )

  const paragraphs = useMemo(() => {
    const t = doc.data?.text ?? ""
    // A call arrives as "Speaker: words" paragraphs; a release as one long
    // extracted run. Either way, break on blank lines, else on sentence
    // runs so a 40,000-character release reads as prose rather than a wall.
    if (t.includes("\n\n")) return t.split(/\n{2,}/).map(p => p.trim()).filter(Boolean)
    // Sentence ends followed by a capital start; "Item 2.02" and "$37.5
    // billion" keep their dots. Three sentences to a paragraph.
    const sentences = t.split(/(?<=[.!?])\s+(?=[A-Z"“(])/)
    const out: string[] = []
    for (let i = 0; i < sentences.length; i += 3) out.push(sentences.slice(i, i + 3).join(" ").trim())
    return out.filter(Boolean)
  }, [doc.data])

  return (
    <Widget span={span} symbol={symbol} title="Earnings transcript" subtitle={subtitle}
            // A TALL BOX IS FOR A DOCUMENT, NOT A SENTENCE (2026-09-28, the
            // reader: "this is blank mostly"). The panel reserved 520px and
            // more whenever a transcript MIGHT be read, so a one-line refusal
            // sat at the top of an otherwise empty card the height of the
            // screen. It takes its content's height unless there is actually a
            // document to scroll.
            scroll={unkeyed || list.data?.error || rows.length === 0
              ? undefined : (scroll ?? "max(520px, calc(100vh - 320px))")}
            actions={rows.length > 1 && !unkeyed ? (
              <select value={id ?? ""} onChange={e => setPicked(e.target.value)}
                      aria-label="Which document" className={`${fieldCls} h-[24px] max-w-[260px] py-0 text-caption`}>
                {/* The source rides on each option: a call and a release for
                    the same quarter are otherwise told apart only by wording
                    the publisher chose. */}
                {rows.map(r => (
                  <option key={r.id} value={r.id}>
                    {r.title}{r.date ? ` · ${r.date}` : ""}
                    {r.from === "news" ? ` · ${r.source ?? "news feed"}` : ""}
                  </option>
                ))}
              </select>
            ) : undefined}>
      {list.isPending ? <Empty>loading…</Empty>
        : list.isError ? <QueryFailure error={list.error}>the transcript source is unavailable right now</QueryFailure>
        : list.data?.error ? <Empty>{list.data.error}</Empty>
        : unkeyed ? (
          <div className="px-3 py-4 text-body leading-[1.55] text-muted-foreground">
            <p className="font-semibold text-foreground">No transcript source is keyed.</p>
            <p className="mt-1.5">
              Recorded earnings calls come from a vendor that records them. Add a <span className="font-medium text-foreground">Finnhub</span> or{" "}
              <span className="font-medium text-foreground">Financial Modeling Prep</span> key under Transcripts on the{" "}
              <Link to="/account" className="text-accent-700 underline underline-offset-2">Account page</Link>{" "}
              and this panel shows {symbol}'s calls, speaker by speaker, with guidance extraction over the text.
              Transcripts sit behind each vendor's own plan, above the keys that serve the rest of this
              terminal: Finnhub's on its paid tiers, and Financial Modeling Prep's on Ultimate — a Premium
              key is refused (measured 2026-09-14).
            </p>
            {release?.url && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <span>
                  Until then, the company&apos;s own results release is on EDGAR:{" "}
                  <a href={release.url} target="_blank" rel="noopener noreferrer"
                     className="inline-flex items-center gap-1 text-accent-700 hover:underline">
                    {release.title}{release.date ? ` · ${release.date}` : ""} <ExternalLink className="h-[11px] w-[11px]" />
                  </a>
                </span>
                {aiOn && release.id && (
                  <Btn size="sm" variant="strong" disabled={take.isPending} onClick={() => take.mutate(release.id)}>
                    <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
                    {take.isPending ? "Reading release" : "Key takeaways"}
                  </Btn>
                )}
              </div>
            )}
            {take.isError && (
              <p className="mt-2 text-caption text-loss">
                Could not summarize this release — {String((take.error as Error)?.message ?? take.error)}
              </p>
            )}
            {activeNote && renderTakeaways(activeNote)}
            {release?.id && (
              <DocumentQA
                docKey={`transcript:${symbol}:${release.id}`}
                payload={{ kind: "transcript", symbol, id: release.id }}
                placeholder="Ask a follow-up about this earnings release"
                suggestions={["What changed in guidance?", "What drove revenue and margins?"]}
                className="mt-3"
              />
            )}
          </div>
        )
        : rows.length === 0 ? <Empty>no earnings calls on record for {symbol}</Empty>
        : doc.isPending ? <Empty>reading the document…</Empty>
        : doc.isError || !doc.data ? <Empty>that document could not be read from the source</Empty> : (
        <>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-row-rule px-3 py-2 text-caption text-muted-foreground">
            <span className="font-semibold text-foreground">{doc.data.title}</span>
            {doc.data.date && <span className="num">{doc.data.date}</span>}
            {doc.data.url && (
              <a href={doc.data.url} target="_blank" rel="noopener noreferrer"
                 className="inline-flex items-center gap-1 text-accent-700 hover:underline">
                open the source <ExternalLink className="h-[11px] w-[11px]" />
              </a>
            )}
            {aiOn && id && (
              <div className="ml-auto">
                <Btn size="sm" variant="strong" disabled={take.isPending} onClick={() => take.mutate(id)}>
                  <Sparkles className="h-[11px] w-[11px]" aria-hidden="true" />
                  {take.isPending ? "Reading document" : activeNote ? "Refresh takeaways" : "Key takeaways"}
                </Btn>
              </div>
            )}
          </div>
          {take.isError && (
            <p className="px-3 pt-2 text-caption text-loss">
              Could not summarize this document — {String((take.error as Error)?.message ?? take.error)}
            </p>
          )}
          {activeNote && <div className="border-b border-row-rule px-3 pb-3">{renderTakeaways(activeNote)}</div>}
          {id && (
            <div className="border-b border-row-rule px-3 py-2.5">
              <DocumentQA
                docKey={`transcript:${symbol}:${id}`}
                payload={{ kind: "transcript", symbol, id }}
                placeholder="Ask a follow-up about this transcript"
                suggestions={["What changed in guidance?", "What risks did management mention?"]}
              />
            </div>
          )}
          {/* GUIDANCE, IN THE COMPANY'S OWN SENTENCES (2026-09-29). Above the
              document because that is what a reader opens it for, and INSIDE
              it because a quote and its source belong together — every one of
              these is a verbatim substring of the text below, re-checked
              server-side before it was sent.
              THEY ARE NOT PARSED INTO FIGURES. "13% to 16%" in a revenue field
              would drop "approximately", "or better" and the fact that it is
              growth rather than a level. And they are in the document's own
              order, never ranked: which sentence matters is the reader's. */}
          {(doc.data?.guidance?.length ?? 0) > 0 && (
            <div className="border-b border-row-rule bg-panel/60 px-3 py-2.5">
              <p className="text-label font-medium text-muted-foreground">
                Guidance · the company's own words
              </p>
              <ul className="mt-1.5 space-y-1.5">
                {doc.data!.guidance!.map((q, i) => (
                  <li key={i} className="border-l-2 border-card-rule pl-2.5 text-body leading-[1.5]">
                    {q}
                  </li>
                ))}
              </ul>
              <p className="mt-1.5 text-caption text-muted-foreground">
                Quoted from the document below, unedited. Nothing here is a reading of it —
                what the figures mean is yours to judge.
              </p>
            </div>
          )}
          <div className="space-y-3 px-3 py-3 text-body leading-[1.55]">
            {paragraphs.map((p, i) => {
              const m = kind === "call" ? p.match(/^([^:]{2,60}):\s/) : null
              return (
                <p key={i}>
                  {m ? <><span className="font-semibold">{m[1]}:</span> {p.slice(m[0].length)}</> : p}
                </p>
              )
            })}
          </div>
        </>
      )}
    </Widget>
  )
}
