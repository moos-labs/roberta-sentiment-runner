#!/usr/bin/env python3
"""Tests for the short-form relevance check in scripts/fetch_headlines.py (1017).
Fixed synthetic headlines, no network."""
import json
import os
import sys
import tempfile
import types

sys.dont_write_bytecode = True
try:
    import requests  # noqa: F401
except ImportError:
    sys.modules["requests"] = types.ModuleType("requests")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_headlines as F  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def run(ticker, feed):
    """Run main() with gnews mocked: feed[query] -> list of titles."""
    seen = []
    def fake(q, lang, country, days):
        seen.append(q)
        return [{"title": t, "date": ""} for t in feed.get(q, [])]
    og, ot, oa = F.gnews, F.translate_ar_en, sys.argv
    F.gnews = fake
    F.translate_ar_en = lambda t: "EN:" + t
    d = tempfile.mkdtemp()
    out = os.path.join(d, "h.json")
    sys.argv = ["x", "--ticker", ticker, "--out", out]
    try:
        F.main()
    finally:
        F.gnews, F.translate_ar_en, sys.argv = og, ot, oa
    return json.load(open(out)), seen


ATQA = F.ALIASES["ATQA.CA"]["ar"]
check("fixture: ATQA full name is the dashed legal name", ATQA == "مصر الوطنية للصلب - عتاقة", ATQA)
district = "حريق في منطقة عتاقة بالسويس"
company = "عتاقة: مصر الوطنية للصلب تعلن نتائج الأعمال"
english_alias = "Ataqa steel mill expands output"
ticker_only = "ATQA shares rise"
check("ATQA district headline (short form only) is rejected",
      not F.short_form_relevant(district, F.ALIASES["ATQA.CA"], "ATQA.CA", "عتاقة"))
check("ATQA company headline (short form plus a full-name word) passes",
      F.short_form_relevant(company, F.ALIASES["ATQA.CA"], "ATQA.CA", "عتاقة"))
check("a headline with the English alias word passes",
      F.short_form_relevant("Misr National Steel output up عتاقة", F.ALIASES["ATQA.CA"], "ATQA.CA", "عتاقة"))
check("a headline carrying the ticker code passes",
      F.short_form_relevant("ATQA عتاقة", F.ALIASES["ATQA.CA"], "ATQA.CA", "عتاقة"))
check("a generic word alone (مصر) does not pass",
      not F.short_form_relevant("عتاقة مصر السويس", F.ALIASES["ATQA.CA"], "ATQA.CA", "عتاقة"))
# parenthesised short form (OCDI / SODIC)
check("OCDI: a SODIC-only headline is rejected, one with another name word passes",
      not F.short_form_relevant("سوديك تطلق مشروع", F.ALIASES["OCDI.CA"], "OCDI.CA", "سوديك")
      and F.short_form_relevant("السادس من اكتوبر للتنميه (سوديك) توزع", F.ALIASES["OCDI.CA"], "OCDI.CA", "سوديك"))
# whole flow
scored, seen = run("ATQA.CA", {ATQA: [], "عتاقة": [district, company],
                               "Misr National Steel - Ataqa": ["Ataqa Steel in English"]})
check("flow: the short query ran", "عتاقة" in seen, str(seen))
check("flow: district headline not scored, company headline scored, English unaffected",
      scored == ["Ataqa Steel in English", "EN:" + company] or sorted(scored) == sorted(["Ataqa Steel in English", "EN:" + company]),
      str(scored))
scored, _ = run("ATQA.CA", {ATQA: [district]})
check("flow: a full-name query result is NOT filtered (district text kept)", scored == ["EN:" + district], str(scored))
print("test_fetch_headlines: %d passed, %d failed" % (N["pass"], N["fail"]))
sys.exit(1 if N["fail"] else 0)
