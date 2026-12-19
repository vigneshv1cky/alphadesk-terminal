"""OpenCode Go / OpenAI-compatible AI tools (2026-12-13):
- Plain English news explanation with verbatim jargon verification & cache
- Press-release earnings announcement AI fallback with verbatim quote check
- Exhibit 99.1 / 8-K & 6-K on-request figure extraction with verbatim check
- Remote embeddings backend in semantic.py (zero local PyTorch)
- Non-English web-search filter in webnews.py
"""
from alphadesk import ai_client, semantic
from alphadesk.ingest import earnings_announcements as ea
from alphadesk.ingest import filed_figures, news_explain
from alphadesk.providers import webnews


def test_extract_json_and_verbatim_quote_check():
    assert ai_client.extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert ai_client.extract_json('Here is it: {"ok": true} done') == {"ok": True}
    assert ai_client.extract_json("not json") is None
    assert ai_client.quote_in_text("Q3 revenue rose 22% to $1.4B", "In Q3\nrevenue  rose 22% to $1.4B year over year.")
    assert ai_client.quote_in_text("“non-GAAP”", 'Reported "non-GAAP" diluted EPS of $0.85.')
    assert not ai_client.quote_in_text("invented number $9.9B", "Reported revenue of $1.4B.")
    assert ai_client.chat_model() == "deepseek-v4.1-flash-fast"
    assert ai_client.deep_model() == "deepseek-v4.1-flash"


def test_non_english_web_search_filter():
    assert webnews.is_likely_english("NVIDIA reports record data center revenue in Q3")
    assert not webnews.is_likely_english("英伟达公布第三季度财报营收创新高")
    assert not webnews.is_likely_english("Aktie von Nvidia steigt nach den Quartalszahlen und übertrifft die Erwartungen der Unternehmen")
    assert not webnews.is_likely_english("Les résultats de la société pour le trimestre avec des ventes en hausse sur la bourse")
    assert not webnews.is_likely_english("Las acciones de la empresa suben por los resultados del trimestre con fuerte demanda")


def test_explain_article_verifies_jargon_and_caches(store, monkeypatch):
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    uid = store.ensure_local_user()
    store.save_articles([{
        "id": "art-1", "title": "Acme files 424B5 prospectus for $50M ATM offering",
        "summary": "Acme Corp announced an at-the-market equity offering under its shelf registration.",
        "source": "Business Wire", "url": "https://example.com/1",
        "published_at": "2026-12-13T14:00:00Z", "tickers": ["ACME", "SPY"],
    }], owner=uid)

    calls = []
    def fake_chat_json(msgs, **kw):
        calls.append(1)
        return {
            "plain_english": "Acme is selling up to $50M of new shares directly into the open market.",
            "key_facts": ["Up to $50M share sale via 424B5 prospectus"],
            "jargon": [
                {"term": "424B5", "meaning": "An SEC filing used to sell new shares under an existing shelf registration."},
                {"term": "EBITDA", "meaning": "Should be dropped because EBITDA is not in the article."},
            ],
            "primary_tickers": ["ACME", "FAKE"],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat_json)

    first = news_explain.explain_article("art-1", uid)
    assert first["cached"] is False
    assert [j["term"] for j in first["jargon"]] == ["424B5"]
    assert first["primary_tickers"] == ["ACME"]
    assert len(calls) == 1

    # Second call served straight from ai_cache with zero model calls.
    second = news_explain.explain_article("art-1", uid)
    assert second["cached"] is True and second["plain_english"] == first["plain_english"]
    assert len(calls) == 1


def test_earnings_announcement_ai_fallback_requires_verbatim_quote(store, monkeypatch):
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    monkeypatch.setattr(ai_client, "decide", lambda state, q, **kw: {"is_earnings_date": {"type": "noul", "noul": 0.92}})
    monkeypatch.setattr(ai_client, "chat_json", lambda msgs, **kw: {
        "is_earnings_announcement": True,
        "report_date": "2026-12-18",
        "session": "AMC",
        "verbatim_quote": "Q4 financial results on December 18 after the closing bell",
    })
    good = ea.parse_announcement_ai(
        "Acme sets date for Q4 financial results",
        "Management will share Q4 financial results on December 18 after the closing bell.",
        "2026-12-10T12:00:00Z", owner="u1",
    )
    assert good is not None and good["report_date"] == "2026-12-18" and good["session"] == "AMC"

    # A hallucinated quote not present in the release is rejected.
    bad = ea.parse_announcement_ai(
        "Beta sets Q4 earnings call",
        "Details to follow next week.",
        "2026-12-10T12:00:00Z", owner="u1",
    )
    assert bad is None


def test_exhibit99_extraction_drops_unverified_figures_and_caches(store, monkeypatch):
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    from alphadesk.ingest import edgar
    monkeypatch.setattr(edgar, "recent_filings", lambda sym, forms=None, limit=20: [
        {"accession": "0001-26-000010", "form": "8-K", "filing_date": "2026-12-13", "items": "2.02", "url": "https://sec.gov/ex.htm"},
    ])
    monkeypatch.setattr(edgar, "fetch_filing_with_exhibits", lambda url, max_chars=24000: (
        "Exhibit 99.1: Third quarter revenue increased 18% to $2.15 billion compared to $1.82 billion a year ago. "
        "The company expects Q4 revenue between $2.20 billion and $2.30 billion."
    ))
    calls = []
    def fake_chat(msgs, **kw):
        calls.append(1)
        return {
            "period_label": "Q3 FY2026",
            "currency": "USD",
            "items": [
                {"label": "Revenue", "value": "$2.15 billion", "prior": "$1.82 billion",
                 "quote": "Third quarter revenue increased 18% to $2.15 billion"},
                {"label": "Invented EPS", "value": "$9.99", "prior": None,
                 "quote": "Diluted EPS was $9.99 per share"},
            ],
            "guidance": [
                {"label": "Q4 Revenue", "value": "$2.20B - $2.30B",
                 "quote": "expects Q4 revenue between $2.20 billion and $2.30 billion"},
            ],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    got = filed_figures.extract_release_figures("TEST", "2026-12-13", owner="u1")
    assert got["found"] is True and got["cached"] is False
    assert [i["label"] for i in got["items"]] == ["Revenue"]
    assert [g["label"] for g in got["guidance"]] == ["Q4 Revenue"]
    assert len(calls) == 1

    again = filed_figures.extract_release_figures("TEST", "2026-12-13", owner="u1")
    assert again["cached"] is True and len(calls) == 1


def test_remote_embeddings_backend_works_without_local_torch(monkeypatch):
    monkeypatch.setenv("ALPHADESK_SEMANTIC_SEARCH", "on")
    monkeypatch.setenv("ALPHADESK_EMBED_BACKEND", "remote")
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    monkeypatch.setenv("ALPHADESK_AI_EMBED_MODEL", "qwen3-embedding-8b")
    assert semantic.backend() == "remote"
    assert semantic.active_model_id() == "remote:qwen3-embedding-8b"
    assert semantic.ready() is True
    monkeypatch.setattr(ai_client, "embed", lambda texts, **kw: [[1.0, 0.0, 0.0, 0.0] for _ in texts])
    vecs = semantic.encode(["headline one", "headline two"])
    assert vecs is not None and len(vecs) == 2 and len(vecs[0]) == 4


def test_semantic_owner_index_builds_once_under_concurrency_and_uses_float16(store, monkeypatch):
    import threading
    import time as _time
    import numpy as np

    monkeypatch.setenv("ALPHADESK_SEMANTIC_SEARCH", "on")
    monkeypatch.setenv("ALPHADESK_EMBED_BACKEND", "remote")
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    semantic._index.clear()
    semantic._owner_locks.clear()

    db_calls = []
    v = semantic.pack([1.0, 0.0, 0.0, 0.0])
    def slow_vectors(owner, mid, since):
        db_calls.append(1)
        _time.sleep(0.05)
        return [{"article_id": "a1", "vec": v, "embedded_at": "2026-12-13T20:00:00Z", "published_at": "2026-12-13T19:59:00Z"}]
    monkeypatch.setattr(store, "news_vectors_since", slow_vectors)

    results = []
    threads = [threading.Thread(target=lambda: results.append(semantic._owner_index("u-conc"))) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(db_calls) == 1
    assert results[0]["mat"].dtype == np.float16
    assert results[0]["ids"] == ["a1"]


def test_ai_routes_refuse_when_key_unset_and_keys_reports_status(client, monkeypatch):
    monkeypatch.delenv("ALPHADESK_AI_API_KEY", raising=False)
    keys_body = client.get("/api/keys").json()
    assert keys_body["ai_enabled"] is False
    assert client.post("/api/news/explain", json={"article_id": "x"}).status_code == 503
    assert client.post("/api/earnings/filed/NVDA/extract").status_code == 503
    assert client.post("/api/filings/explain", json={"url": "https://www.sec.gov/Archives/edgar/data/1/a.htm"}).status_code == 503
    assert client.post("/api/symbol/NVDA/why-moving").status_code == 503


def test_filing_explain_rejects_non_sec_url_verifies_quotes_and_caches(store, monkeypatch):
    import pytest
    from alphadesk.ingest import edgar, filing_explain

    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    assert filing_explain.is_sec_url("https://www.sec.gov/Archives/edgar/data/1/a.htm")
    assert not filing_explain.is_sec_url("https://evil.example.com/a.htm")
    with pytest.raises(ValueError):
        filing_explain.explain_filing("https://evil.example.com/a.htm", owner="u1")

    monkeypatch.setattr(edgar, "fetch_filing_with_exhibits", lambda url, max_chars=24000: (
        "Form 424B5: The Company may offer and sell shares of common stock having an aggregate offering price "
        "of up to $75,000,000 from time to time through an at-the-market equity program."
    ))
    calls = []
    def fake_chat(msgs, **kw):
        calls.append(1)
        return {
            "plain_english": "The company is setting up an at-the-market share sale for up to $75M.",
            "category": "dilution_offering",
            "dilution": {
                "present": True,
                "summary": "Up to $75M of new common stock sold directly into the market.",
                "quote": "aggregate offering price of up to $75,000,000 from time to time",
            },
            "key_facts": [
                {"fact": "Up to $75M ATM common stock sale", "quote": "aggregate offering price of up to $75,000,000"},
                {"fact": "Invented reverse split", "quote": "1-for-20 reverse stock split effective Monday"},
            ],
            "jargon": [
                {"term": "424B5", "meaning": "Prospectus supplement used to sell shares under a shelf."},
                {"term": "EBITDA", "meaning": "Not in text -> dropped."},
            ],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    res = filing_explain.explain_filing(
        "https://www.sec.gov/Archives/edgar/data/1/424b5.htm",
        form="424B5", company="Acme Corp", accession="0001-26-000099", owner="u1",
    )
    assert res["cached"] is False and res["dilution"]["present"] is True
    assert [f["fact"] for f in res["key_facts"]] == ["Up to $75M ATM common stock sale"]
    assert [j["term"] for j in res["jargon"]] == ["424B5"]
    assert len(calls) == 1

    again = filing_explain.explain_filing(
        "https://www.sec.gov/Archives/edgar/data/1/424b5.htm",
        form="424B5", company="Acme Corp", accession="0001-26-000099", owner="u1",
    )
    assert again["cached"] is True and len(calls) == 1


def test_why_moving_fast_path_empty_and_verifies_source_citations(store, monkeypatch):
    from datetime import datetime, timezone
    from alphadesk.ingest import edgar, mover_brief

    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    uid = store.ensure_local_user()
    monkeypatch.setattr(edgar, "recent_filings", lambda sym, limit=10: [])
    calls = []
    monkeypatch.setattr(ai_client, "chat_json", lambda msgs, **kw: calls.append(1) or {})

    # Empty fast-path: zero news + zero filings -> zero AI calls.
    empty = mover_brief.why_moving("QUIET", uid)
    assert empty["has_catalyst"] is False and empty["bullets"] == [] and len(calls) == 0

    # With a real stored headline + recent 8-K: verifies citations and caches.
    now_iso = datetime.now(timezone.utc).isoformat()
    store.save_articles([{
        "id": "m-1", "title": "Acme wins $200M defense contract",
        "summary": "Five-year award announced this morning.",
        "source": "Reuters", "url": "https://example.com/m1",
        "published_at": now_iso, "tickers": ["ACME"],
    }], owner=uid)
    monkeypatch.setattr(edgar, "recent_filings", lambda sym, limit=10: [
        {"accession": "0001-26-000055", "form": "8-K", "filing_date": now_iso[:10], "items": "1.01", "url": "https://www.sec.gov/1"},
    ])
    def fake_brief(msgs, **kw):
        calls.append(1)
        return {
            "has_catalyst": True,
            "summary": "Acme announced a $200M five-year defense contract and filed an Item 1.01 8-K.",
            "bullets": [
                {"text": "Won a $200M five-year defense contract.", "source_ids": ["N1", "F1", "FAKE99"]},
                {"text": "Uncited claim dropped.", "source_ids": ["NONEXISTENT"]},
            ],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_brief)

    got = mover_brief.why_moving("ACME", uid)
    assert got["has_catalyst"] is True and got["cached"] is False
    assert len(got["bullets"]) == 1 and got["bullets"][0]["source_ids"] == ["N1", "F1"]
    assert [s["id"] for s in got["sources"]] == ["N1", "F1"]
    assert len(calls) == 1

    again = mover_brief.why_moving("ACME", uid)
    assert again["cached"] is True and len(calls) == 1


def test_transcript_takeaways_verifies_quotes_and_caches(store, monkeypatch):
    from alphadesk.desk import transcripts
    from alphadesk.ingest import transcript_takeaways

    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    doc_text = (
        "CEO: Q3 revenue grew 25% year over year to $4.2 billion driven by cloud demand. "
        "CFO: We expect Q4 revenue between $4.4 billion and $4.6 billion. "
        "Supply chain constraints remain a modest near-term headwind. "
        "Analyst: How is gross margin trending? CFO: Gross margin expanded 180 bps to 62.4%."
    )
    monkeypatch.setattr(transcripts, "get_transcript", lambda sym, doc_id: {
        "symbol": sym, "id": doc_id, "title": "Q3 2026 Call", "date": "2026-12-10",
        "url": "https://sec.gov/call", "text": doc_text,
    })
    calls = []
    def fake_chat(msgs, **kw):
        calls.append(1)
        return {
            "plain_english": "Revenue rose 25% to $4.2 billion on cloud demand, with Q4 guided to $4.4B-$4.6B.",
            "guidance": [
                {"item": "Q4 revenue guided to $4.4B-$4.6B", "quote": "We expect Q4 revenue between $4.4 billion and $4.6 billion."},
                {"item": "Invented FY27 guidance", "quote": "We expect $25 billion in fiscal 2027."},
            ],
            "drivers": [{"item": "Cloud demand lifted revenue 25% to $4.2B", "quote": "Q3 revenue grew 25% year over year to $4.2 billion driven by cloud demand."}],
            "risks": [{"item": "Near-term supply chain constraints", "quote": "Supply chain constraints remain a modest near-term headwind."}],
            "qa_highlights": [{"item": "Gross margin expanded 180 bps to 62.4%", "quote": "Gross margin expanded 180 bps to 62.4%."}],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    res = transcript_takeaways.extract_takeaways("ACME", "doc-1", owner="u1")
    assert res["cached"] is False
    assert [g["item"] for g in res["guidance"]] == ["Q4 revenue guided to $4.4B-$4.6B"]
    assert len(res["drivers"]) == 1 and len(res["risks"]) == 1 and len(res["qa_highlights"]) == 1
    assert len(calls) == 1

    again = transcript_takeaways.extract_takeaways("ACME", "doc-1", owner="u1")
    assert again["cached"] is True and len(calls) == 1


def test_form4_tags_10b5_1_checkbox_footnote_ai_and_discretionary(store, monkeypatch):
    from alphadesk.ingest import insider

    xml_checkbox = b"""<?xml version="1.0"?>
    <ownershipDocument>
      <issuer><issuerName>Acme</issuerName><issuerTradingSymbol>ACME</issuerTradingSymbol></issuer>
      <reportingOwner><reportingOwnerId><rptOwnerName>Jane Doe</rptOwnerName></reportingOwnerId>
        <reportingOwnerRelationship><isOfficer>1</isOfficer><officerTitle>CEO</officerTitle></reportingOwnerRelationship>
      </reportingOwner>
      <aff10b5One>1</aff10b5One>
      <nonDerivativeTable>
        <nonDerivativeTransaction>
          <securityTitle><value>Common Stock</value></securityTitle>
          <transactionDate><value>2026-12-10</value></transactionDate>
          <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>10000</value></transactionShares>
            <transactionPricePerShare><value>50.00</value></transactionPricePerShare>
            <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode>
          </transactionAmounts>
        </nonDerivativeTransaction>
      </nonDerivativeTable>
    </ownershipDocument>"""
    r1 = insider._parse_form4(xml_checkbox, "2026-12-11", "https://sec.gov/1")
    assert r1[0]["plan_10b5_1"] is True and r1[0]["plan_basis"] == "sec_checkbox"

    # Ambiguous footnote mentioning an automatic written plan without saying '10b5-1' -> Jev 1.14 decision model
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    monkeypatch.setattr(ai_client, "decide", lambda state, q, **kw: {"is_10b5_1": {"type": "noul", "noul": 0.91}})
    xml_ai = b"""<?xml version="1.0"?>
    <ownershipDocument>
      <issuer><issuerName>Acme</issuerName><issuerTradingSymbol>ACME</issuerTradingSymbol></issuer>
      <reportingOwner><reportingOwnerId><rptOwnerName>John Roe</rptOwnerName></reportingOwnerId>
        <reportingOwnerRelationship><isDirector>1</isDirector></reportingOwnerRelationship>
      </reportingOwner>
      <aff10b5One>0</aff10b5One>
      <nonDerivativeTable>
        <nonDerivativeTransaction>
          <securityTitle><value>Common Stock</value></securityTitle>
          <transactionDate><value>2026-12-10</value></transactionDate>
          <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>5000</value><footnoteId id="F1"/></transactionShares>
            <transactionPricePerShare><value>48.00</value></transactionPricePerShare>
            <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode>
          </transactionAmounts>
        </nonDerivativeTransaction>
        <nonDerivativeTransaction>
          <securityTitle><value>Common Stock</value></securityTitle>
          <transactionDate><value>2026-12-10</value></transactionDate>
          <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>2000</value></transactionShares>
            <transactionPricePerShare><value>47.50</value></transactionPricePerShare>
            <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
          </transactionAmounts>
        </nonDerivativeTransaction>
      </nonDerivativeTable>
      <footnotes>
        <footnote id="F1">Shares sold automatically under a pre-arranged written trading plan adopted on May 1, 2026.</footnote>
      </footnotes>
    </ownershipDocument>"""
    r2 = insider._parse_form4(xml_ai, "2026-12-11", "https://sec.gov/2")
    assert r2[0]["plan_10b5_1"] is True and r2[0]["plan_basis"] == "ai_footnote"
    assert "pre-arranged written trading plan" in (r2[0]["footnote"] or "")
    assert r2[1]["plan_10b5_1"] is False and r2[1]["plan_basis"] == "discretionary"


def test_form4_cache_upgrades_legacy_rows_missing_plan_basis(store, monkeypatch):
    from alphadesk.ingest import edgar, insider

    insider._insider_cache.clear()
    acc = "0001-26-000777"
    # Pre-PR-#235 cached row with no plan_basis field.
    store.insider_form4_put(acc, "NVDA", [{"symbol": "NVDA", "transaction_code": "S", "owner_name": "Old"}])
    monkeypatch.setattr(edgar, "cik_for", lambda sym: "0001045810")
    monkeypatch.setattr(edgar, "get_json", lambda url: {"filings": {"recent": {
        "form": ["4"], "accessionNumber": [acc], "primaryDocument": ["form4.xml"], "filingDate": ["2026-12-10"],
    }}})
    monkeypatch.setattr(edgar, "_get", lambda url: b"""<?xml version="1.0"?>
    <ownershipDocument>
      <issuer><issuerName>NVIDIA</issuerName><issuerTradingSymbol>NVDA</issuerTradingSymbol></issuer>
      <reportingOwner><reportingOwnerId><rptOwnerName>Jane</rptOwnerName></reportingOwnerId>
        <reportingOwnerRelationship><isOfficer>1</isOfficer></reportingOwnerRelationship>
      </reportingOwner>
      <aff10b5One>1</aff10b5One>
      <nonDerivativeTable><nonDerivativeTransaction>
        <securityTitle><value>Common</value></securityTitle>
        <transactionDate><value>2026-12-10</value></transactionDate>
        <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
        <transactionAmounts><transactionShares><value>100</value></transactionShares>
          <transactionPricePerShare><value>130</value></transactionPricePerShare>
          <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode>
        </transactionAmounts>
      </nonDerivativeTransaction></nonDerivativeTable>
    </ownershipDocument>""")

    trades = insider.get_insider_trades("NVDA", limit=5)
    assert trades and trades[0]["plan_10b5_1"] is True and trades[0]["plan_basis"] == "sec_checkbox"
    assert store.insider_form4_get([acc])[acc][0]["plan_basis"] == "sec_checkbox"


def test_mover_brief_classifies_crypto_fx_commodity_and_single_stock_etf(store, monkeypatch):
    from datetime import datetime, timezone
    from alphadesk.ingest import mover_brief

    assert mover_brief.classify_asset("BTC-USD")[0] == "crypto"
    assert mover_brief.classify_asset("EURUSD")[0] == "fx"
    assert mover_brief.classify_asset("USDJPY=X")[0] == "fx"
    assert mover_brief.classify_asset("GC=F")[0] == "commodity"
    assert mover_brief._underlying_ticker_from_fund_name("TSLL", "Direxion Daily TSLA Bull 2X Shares") == "TSLA"
    assert mover_brief._underlying_ticker_from_fund_name("SPY", "SPDR S&P 500 ETF Trust") is None

    # Crypto uses cryptonews selector over stored window (even without exact BTC-USD tag)
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    mover_brief._win_memo.clear()
    uid = store.ensure_local_user()
    now_iso = datetime.now(timezone.utc).isoformat()
    store.save_articles([
        {"id": "c-1", "title": "Bitcoin climbs above $105,000 as spot crypto ETF inflows accelerate",
         "summary": "Digital asset funds drew $900M in net inflows.", "source": "Reuters",
         "url": "https://example.com/c1", "published_at": now_iso, "tickers": ["COIN"]},
        {"id": "fx-1", "title": "Euro weakens against the dollar after ECB signals dovish rate path",
         "summary": "EUR/USD slid 0.7% in European trading.", "source": "Reuters",
         "url": "https://example.com/fx1", "published_at": now_iso, "tickers": []},
    ], owner=uid)
    monkeypatch.setattr(ai_client, "chat_json", lambda msgs, **kw: {
        "has_catalyst": True,
        "summary": "Driven by the matched macro/crypto headline.",
        "bullets": [{"text": "Matched headline drove the move.", "source_ids": ["N1"]}],
    })

    btc = mover_brief.why_moving("BTC-USD", uid)
    assert btc["has_catalyst"] is True and btc["news_count"] >= 1
    eur = mover_brief.why_moving("EURUSD", uid)
    assert eur["has_catalyst"] is True and eur["news_count"] >= 1


def test_mover_brief_reads_form_6k_excerpt_and_cleans_company_query(store, monkeypatch):
    from datetime import datetime, timezone
    from alphadesk.ingest import edgar, mover_brief

    assert mover_brief._clean_company_query("Tantech Holdings Ltd. Class A Common Shares", "TANH") == "Tantech Holdings TANH"
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    uid = store.ensure_local_user()
    now_iso = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(edgar, "recent_filings", lambda sym, limit=10: [
        {"accession": "0001-26-000600", "form": "6-K", "filing_date": now_iso[:10], "items": "", "url": "https://www.sec.gov/6k.htm"},
    ])
    monkeypatch.setattr(edgar, "fetch_filing_with_exhibits", lambda url, max_chars=8000: (
        "COVER PAGE ... EXPLANATORY NOTE Tantech Holdings Ltd reports interim financial results for the six months ended June 30, 2026."
    ))
    seen_prompt = []
    def fake_chat(msgs, **kw):
        seen_prompt.append(msgs[-1]["content"])
        return {
            "has_catalyst": True,
            "summary": "Tantech furnished a Form 6-K reporting its interim six-month financial results.",
            "bullets": [{"text": "Reported interim results for six months ended June 30, 2026.", "source_ids": ["F1"]}],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    res = mover_brief.why_moving("TANH", uid)
    assert res["has_catalyst"] is True
    assert "interim financial results" in seen_prompt[0]

    # Halted stock with zero news/filings explains the halt code immediately (0 AI calls)
    monkeypatch.setattr(edgar, "recent_filings", lambda sym, limit=8: [])
    h = mover_brief.why_moving("HALT1", uid, kind="halt", halt_code="T1", halt_reason="News pending")
    assert h["has_catalyst"] is True and "T1" in h["summary"]
    assert "material news" in (h["why_direction"] or "").lower()
    h2 = mover_brief.why_moving("HALT2", uid, kind="halt", halt_code="LUDP", halt_reason="Volatility")
    assert "volatility" in (h2["why_direction"] or "").lower()


def test_mover_brief_freshness_trigger_and_price_context(store, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from alphadesk.ingest import edgar, mover_brief

    bars = [
        {"close": 10.0, "high": 10.4, "low": 9.8, "volume": 500_000},
        {"close": 9.8, "high": 10.1, "low": 9.5, "volume": 520_000},
        {"close": 9.5, "high": 9.9, "low": 9.2, "volume": 480_000},
        {"close": 7.0, "high": 7.5, "low": 6.8, "volume": 600_000},
        {"close": 5.2, "high": 5.8, "low": 5.0, "volume": 550_000},
        {"close": 4.33, "high": 4.9, "low": 4.2, "volume": 500_000},
        {"close": 5.46, "high": 5.6, "low": 4.4, "volume": 1_500_000},
    ]
    ctx = mover_brief.price_context_from_bars(bars)
    assert ctx is not None and ctx["prior_5d_pct"] == -56.7 and ctx["rel_vol"] > 2.5

    # Even with an older 48h stored story, zero stories in the last 16h triggers live search!
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    mover_brief._bar_memo.clear()
    uid = store.ensure_local_user()
    old_iso = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()
    store.save_articles([{
        "id": "mei-old", "title": "Methode plunges after Q2 loss",
        "summary": "Stock dropped 57% to $4.33.", "source": "Reuters",
        "url": "https://example.com/mei", "published_at": old_iso, "tickers": ["MEI"],
    }], owner=uid)
    monkeypatch.setattr(edgar, "recent_filings", lambda sym, limit=8: [])
    monkeypatch.setattr(mover_brief, "_price_context", lambda owner, sym: ctx)
    live_called = []
    monkeypatch.setattr(mover_brief, "_live_web_search_fallback", lambda owner, q, sym, since, limit=6, **kw: live_called.append(q) or [])
    seen = []
    def fake_chat(msgs, **kw):
        seen.append(msgs[-1]["content"])
        return {
            "has_catalyst": False,
            "summary": "No new press release or SEC filing appeared today; MEI is rebounding +26% on 2.8x volume after last week's -56.7% post-earnings drop.",
            "why_direction": "Sharp bounces with no fresh news after a steep selloff are often driven by short covering or oversold buying.",
            "bullets": [{"text": "Prior 5-session drop of -56.7% with latest volume 2.8x average.", "source_ids": ["P1"]}],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    res = mover_brief.why_moving("MEI", uid, kind="gainer", change_pct=26.1)
    assert len(live_called) >= 1
    assert "[P1] PRICE & VOLUME CONTEXT" in seen[0] and "EARLIER NEWS" in seen[0]
    assert res["why_direction"] and "short covering" in res["why_direction"]


def test_doc_qa_answers_news_and_filing_and_drops_hallucinated_quotes(store, monkeypatch):
    import pytest
    from alphadesk.ingest import doc_qa, edgar

    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    uid = store.ensure_local_user()
    store.save_articles([{
        "id": "qa-1", "title": "Acme announces $40M warrant exercise at $5.25 per share",
        "summary": "Holders exercised warrants at an exercise price of $5.25 per share.",
        "source": "GlobeNewswire", "url": "https://example.com/qa1",
        "published_at": "2026-12-13T16:00:00Z", "tickers": ["ACME"],
    }], owner=uid)

    monkeypatch.setattr(ai_client, "chat_json", lambda msgs, **kw: {
        "answer": "The warrant exercise price is $5.25 per share.",
        "quotes": [
            "exercise price of $5.25 per share",
            "hallucinated quote not in document",
        ],
    })

    ans = doc_qa.ask_document(kind="news", question="What is the warrant price?", owner=uid, article_id="qa-1")
    assert "$5.25" in ans["answer"]
    assert ans["quotes"] == ["exercise price of $5.25 per share"]

    with pytest.raises(ValueError):
        doc_qa.ask_document(kind="filing", question="Dilution?", owner=uid, url="https://evil.example.com/f.htm")

    monkeypatch.setattr(edgar, "fetch_filing_with_exhibits", lambda url, max_chars=28000: "The notes mature on June 15, 2031.")
    monkeypatch.setattr(ai_client, "chat_json", lambda msgs, **kw: {
        "answer": "The notes mature on June 15, 2031.",
        "quotes": ["notes mature on June 15, 2031"],
    })
    ans_f = doc_qa.ask_document(kind="filing", question="When do notes mature?", owner=uid,
                                url="https://www.sec.gov/Archives/edgar/data/1/n.htm")
    assert "2031" in ans_f["answer"] and len(ans_f["quotes"]) == 1


def test_company_brief_validates_citations_and_caches(store, monkeypatch):
    from datetime import datetime, timezone
    from alphadesk.ingest import company_brief, edgar, filed_figures, insider

    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    uid = store.ensure_local_user()
    now_iso = datetime.now(timezone.utc).isoformat()
    store.save_articles([{
        "id": "cb-1", "title": "Acme wins hyperscaler AI server order",
        "summary": "Multi-year $500M hardware order.", "source": "Reuters",
        "url": "https://example.com/cb1", "published_at": now_iso, "tickers": ["ACME"],
    }], owner=uid)
    monkeypatch.setattr(filed_figures, "filed_quarter", lambda sym: {
        "period": "quarterly", "period_end": "2026-09-30", "prior_end": "2025-09-30", "currency": "USD",
        "metrics": [{"id": "revenue", "label": "Revenue", "unit": "currency", "value": 1_200_000_000, "change_pct": 28.5}],
    })
    monkeypatch.setattr(edgar, "recent_filings", lambda sym, limit=12: [
        {"accession": "0001-26-000123", "form": "8-K", "filing_date": now_iso[:10], "items": "2.02", "url": "https://www.sec.gov/1"},
    ])
    monkeypatch.setattr(insider, "get_insider_trades", lambda sym, limit=12: [
        {"transaction_date": now_iso[:10], "owner_name": "Jane CEO", "owner_title": "CEO",
         "acquisition_or_disposition": "disposed", "securities_transacted": 10000, "transaction_value": 500000,
         "plan_10b5_1": True, "plan_basis": "sec_checkbox", "filing_url": "https://www.sec.gov/f4"},
    ])

    calls = []
    def fake_chat(msgs, **kw):
        calls.append(1)
        return {
            "overview": "Acme grew revenue 28.5% YoY to $1.20B and landed a $500M hyperscaler order.",
            "what_changed": [{"text": "Won a $500M hyperscaler AI server order.", "source_ids": ["N1", "FAKE"]}],
            "bull_drivers": [{"text": "Revenue expanded 28.5% YoY to $1.20B.", "source_ids": ["X1"]}],
            "bear_drivers": [
                {"text": "CEO sold $500K under a scheduled 10b5-1 plan.", "source_ids": ["I1"]},
                {"text": "Uncited claim dropped.", "source_ids": ["NOPE"]},
            ],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    res = company_brief.generate_brief("ACME", uid)
    assert res["cached"] is False
    assert res["what_changed"][0]["source_ids"] == ["N1"]
    assert len(res["bull_drivers"]) == 1 and len(res["bear_drivers"]) == 1
    assert len(calls) == 1

    # Cached read costs zero AI calls
    got_cached = company_brief.cached_brief("ACME", uid)
    assert got_cached is not None and got_cached["overview"] == res["overview"]
    again = company_brief.generate_brief("ACME", uid)
    assert again["cached"] is True and len(calls) == 1


def test_market_pulse_validates_citations_and_caches(store, monkeypatch):
    from datetime import datetime, timezone
    from alphadesk.ingest import market_pulse, movers, sectors

    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    uid = store.ensure_local_user()
    now_iso = datetime.now(timezone.utc).isoformat()
    store.save_articles([{
        "id": "mp-1", "title": "Treasury yields rise after hot CPI inflation print",
        "summary": "Core CPI came in above forecasts.", "source": "Reuters",
        "url": "https://example.com/mp1", "published_at": now_iso, "tickers": ["SPY"],
    }], owner=uid)
    monkeypatch.setattr(sectors, "sectors", lambda: {
        "benchmark": {"symbol": "SPY", "change_pct": -0.8},
        "sectors": [
            {"symbol": "XLE", "label": "Energy", "change_pct": 1.4},
            {"symbol": "XLK", "label": "Technology", "change_pct": -1.6},
        ],
        "industries": [],
    })
    monkeypatch.setattr(movers, "_treasury", lambda: {
        "tabs": [{"id": "yields", "rows": [{"symbol": "US10Y", "name": "10Y", "price": 4.42, "change": 0.08}]}],
    })
    calls = []
    def fake_chat(msgs, **kw):
        calls.append(1)
        return {
            "headline": "Energy leads while Tech slips on higher yields",
            "overview": "SPY fell 0.8% as the 10-year Treasury yield climbed to 4.42% after hot CPI data.",
            "bullets": [
                {"text": "Energy gained 1.4% while Technology dropped 1.6%.", "source_ids": ["S1", "BOGUS"]},
                {"text": "10Y yield rose to 4.42% following CPI.", "source_ids": ["Y1", "N1"]},
            ],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    res = market_pulse.generate_pulse(uid)
    assert res["cached"] is False and res["bullets"][0]["source_ids"] == ["S1"]
    assert res["leading_sectors"][0]["symbol"] == "XLE" and res["lagging_sectors"][0]["symbol"] == "XLK"
    assert len(calls) == 1
    assert market_pulse.cached_pulse(uid)["headline"] == res["headline"]
    assert market_pulse.generate_pulse(uid)["cached"] is True and len(calls) == 1


def test_why_moving_reads_recent_6k_even_with_multiple_news_stories(tmp_path, monkeypatch):
    """RPGL regression (2026-12-14): even when 2+ generic news stories exist,
    mover_brief must still read the newest material SEC filing excerpt (6-K /
    8-K / 424B5) so an official board-approval 6-K is never skipped."""
    import base64
    import os
    from datetime import datetime, timezone
    monkeypatch.setenv("ALPHADESK_DATA", str(tmp_path))
    monkeypatch.setenv("ALPHADESK_VAULT_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("ALPHADESK_AUTH", "off")
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "test-key")
    from alphadesk import ai_client
    from alphadesk.ingest import mover_brief
    from alphadesk.ledger import store
    store.init()
    uid = store.ensure_local_user()

    now_iso = datetime.now(timezone.utc).isoformat()
    today_iso = now_iso[:10]
    excerpt_urls: list[str] = []
    monkeypatch.setattr(mover_brief, "_filing_excerpt", lambda url, max_chars=2000: excerpt_urls.append(url) or "Board approved AI Business Initiative.")
    monkeypatch.setattr(mover_brief, "_price_context", lambda owner, sym: None)
    monkeypatch.setattr(store, "articles_for_symbol", lambda *a, **k: [
        {"article_id": "n1", "title": "RPGL company overview", "summary": "ERP software in Singapore",
         "source": "Barron's", "url": "https://ex.com/1", "published_at": now_iso, "tickers": ["RPGL"]},
        {"article_id": "n2", "title": "RPGL stock quote update", "summary": "Trading summary",
         "source": "Yahoo", "url": "https://ex.com/2", "published_at": now_iso, "tickers": ["RPGL"]},
    ])
    monkeypatch.setattr("alphadesk.ingest.edgar.recent_filings", lambda *a, **k: [
        {"form": "6-K", "filing_date": today_iso, "accession": "0001-26-RPGL",
         "url": "https://www.sec.gov/Archives/edgar/data/1912884/0001/rpgl6k.htm", "items": ""},
    ])
    monkeypatch.setattr(ai_client, "chat_json", lambda msgs, **kw: {
        "has_catalyst": True,
        "summary": "RPGL filed a Form 6-K announcing board approval of its AI Business Initiative.",
        "why_direction": "Expanding into AI can attract momentum buyers.",
        "bullets": [{"text": "Board approved AI Business Initiative.", "source_ids": ["F1"]}],
    })
    res = mover_brief.why_moving("RPGL", uid, kind="gainer", change_pct=87.41)
    assert excerpt_urls == ["https://www.sec.gov/Archives/edgar/data/1912884/0001/rpgl6k.htm"]
    assert "AI Business Initiative" in res["summary"]

    # Trading-day freshness helper: Monday -> Friday, Sunday -> Friday, Wed -> Tue
    from datetime import date
    assert mover_brief._prev_trading_day(date(2026, 12, 14)) == date(2026, 12, 11)
    assert mover_brief._prev_trading_day(date(2026, 12, 13)) == date(2026, 12, 11)
    assert mover_brief._prev_trading_day(date(2026, 12, 12)) == date(2026, 12, 11)
    assert mover_brief._prev_trading_day(date(2026, 12, 16)) == date(2026, 12, 15)
    assert mover_brief._fmt_et("2026-12-11T06:05:37-05:00") == "Dec 11 · 6:05 AM ET"
    assert mover_brief._fmt_et("2026-12-11") == "Dec 11"

    # KYNB regression (2026-12-16): daily bars carry `ts` datetime objects
    # (not `date`/`t`), and a single 7.2M-share spike must not distort the
    # baseline volume via arithmetic mean.
    kynb_bars = [
        {"ts": datetime(2026, 12, d, 5, 0, tzinfo=timezone.utc), "close": c, "high": c, "low": c, "volume": v}
        for d, c, v in [
            (2, 2.1, 45_000), (3, 2.0, 48_000), (4, 2.0, 42_000), (7, 2.1, 54_000),
            (8, 2.01, 42_000), (9, 2.03, 62_000), (10, 1.90, 56_000),
            (11, 1.775, 33_000), (14, 1.66, 36_000), (15, 2.64, 7_200_000), (16, 2.64, 542_000),
        ]
    ]
    kctx = mover_brief.price_context_from_bars(kynb_bars)
    assert kctx is not None
    assert len(kctx["recent_days"]) == 5
    dec15 = next(x for x in kctx["recent_days"] if x["date"] == "2026-12-15")
    assert dec15["pct"] == 59.0 and dec15["rel_vol"] > 100.0
    assert kctx["rel_vol"] > 10.0  # median baseline (~48K), not distorted mean (~526K)


def test_ai_client_retries_when_reasoning_exhausts_max_tokens(monkeypatch):
    """FBYD regression (2026-12-17): reasoning models can spend all max_tokens
    on internal reasoning and return content=''. ai_client.chat must raise the
    reasoning token floor (>= 3200) and retry once with reasoning_effort='none'
    if content is still empty."""
    from alphadesk import ai_client
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "test-key")
    seen: list[dict] = []
    def fake_post(url, payload, **kw):
        seen.append(dict(payload))
        if len(seen) == 1:
            return {"choices": [{"finish_reason": "length", "message": {"content": "", "reasoning": "thinking..."}}]}
        return {"choices": [{"finish_reason": "stop", "message": {"content": '{"summary":"Recovered cleanly"}'}}]}
    monkeypatch.setattr(ai_client, "_post_json", fake_post)
    out = ai_client.chat([{"role": "user", "content": "hi"}], max_tokens=1400, json_mode=True)
    assert out == '{"summary":"Recovered cleanly"}'
    assert seen[0]["max_tokens"] == 3200
    assert seen[1]["reasoning_effort"] == "none" and seen[1]["max_tokens"] >= 4096


def test_dilution_flag_and_catalyst_tag_helpers():
    from alphadesk.ingest import mover_brief as mb
    d1 = mb.detect_dilution_flag([{"form": "424B5", "filing_date": "2026-12-12", "url": "https://sec.gov/424b5.htm"}])
    assert d1 is not None and d1["label"] == "Dilution · 424B5" and d1["url"] == "https://sec.gov/424b5.htm"
    d2 = mb.detect_dilution_flag([], "Company issued a $1M convertible note and prospectus for resale.")
    assert d2 is not None and d2["label"] == "Dilution risk"
    assert mb.detect_dilution_flag([{"form": "8-K", "filing_date": "2026-12-12"}], "Company won a commercial contract.") is None
    assert mb.catalyst_tag_of(has_catalyst=True, sources=[{"kind": "news"}]) == "catalyst"
    assert mb.catalyst_tag_of(has_catalyst=True, sources=[{"kind": "filing"}]) == "filing"
    assert mb.catalyst_tag_of(has_catalyst=False, dilution_flag=d1) == "dilution"
    assert mb.catalyst_tag_of(has_catalyst=False) == "no_news"
    assert mb.catalyst_tag_of(has_catalyst=True, is_halt=True) == "halt"


def test_edgar_accepted_at_never_returns_future_same_day_clock(monkeypatch):
    """AYTU regression (2026-12-17): at 10:52 AM ET, SEC EDGAR sent true UTC
    '2026-12-17T13:54:19.000Z' (8:54 AM ET). Treating raw digits as NY produced
    1:54 PM ET (3 hours in the future); _accepted_at must detect the future
    clock and convert from UTC to 08:54:19-05:00."""
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo
    from alphadesk.ingest import edgar

    ny = ZoneInfo("America/New_York")
    fake_now = _dt(2026, 12, 17, 10, 52, 0, tzinfo=ny)

    class _FakeDateTime(_dt):
        @classmethod
        def now(cls, tz=None):
            return fake_now if tz else fake_now.replace(tzinfo=None)

    monkeypatch.setattr(edgar, "datetime", _FakeDateTime)
    assert edgar._accepted_at("2026-12-17T13:54:19.000Z", "2026-12-17") == "2026-12-17T08:54:19-05:00"
    # Past same-day local-ET-with-Z still keeps its digits (06:02 AM ET)
    assert edgar._accepted_at("2026-12-17T06:02:45.000Z", "2026-12-17") == "2026-12-17T06:02:45-05:00"

