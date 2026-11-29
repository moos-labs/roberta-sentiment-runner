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
# 1017b F1: OCDI's short form (SODIC) is a verified distinctive name, so a SODIC-only
# headline passes. This replaces the 1017 check that rejected it. ATQA stays strict.
OC = F.ALIASES["OCDI.CA"]
check("1017b F1: OCDI SODIC-only headline passes",
      F.short_form_relevant("سوديك تحقق أرباحا قياسية - Reuters", OC, "OCDI.CA", "سوديك"))
check("1017b F1: OCDI headline with an attached prefix (لسوديك) passes",
      F.short_form_relevant("أرباح لسوديك ترتفع", OC, "OCDI.CA", "سوديك"))
check("1017b F1: OCDI headline with another name word still passes",
      F.short_form_relevant("السادس من اكتوبر للتنميه (سوديك) توزع", OC, "OCDI.CA", "سوديك"))
check("1017b F1: OCDI headline that names no company word is still rejected",
      not F.short_form_relevant("حريق في منطقة بالسويس", OC, "OCDI.CA", "سوديك"))
check("1017b F1: the same short form for another ticker is NOT verified (ATQA district still rejected)",
      not F.short_form_relevant("سوديك تحقق أرباحا", F.ALIASES["ATQA.CA"], "ATQA.CA", "سوديك")
      and not F.short_form_relevant(district, F.ALIASES["ATQA.CA"], "ATQA.CA", "عتاقة"))
check("1017b F1: ATQA is not in VERIFIED_SHORT", "ATQA.CA" not in F.VERIFIED_SHORT)
# whole flow
scored, seen = run("ATQA.CA", {ATQA: [], "عتاقة": [district, company],
                               "Misr National Steel - Ataqa": ["Ataqa Steel in English"]})
check("flow: the short query ran", "عتاقة" in seen, str(seen))
check("flow: district headline not scored, company headline scored, English unaffected",
      scored == ["Ataqa Steel in English", "EN:" + company] or sorted(scored) == sorted(["Ataqa Steel in English", "EN:" + company]),
      str(scored))
scored, _ = run("ATQA.CA", {ATQA: [district]})
check("flow: a full-name query result is NOT filtered (district text kept)", scored == ["EN:" + district], str(scored))
# 1017b F2: the 90-day widening gate counts SCORABLE headlines after translation.
def run_days(ticker, by_days, translate):
    seen_days = []
    def fake(q, lang, country, days):
        seen_days.append(days)
        return [{"title": t, "date": ""} for t in by_days.get(days, []) if q == F.ALIASES[ticker]["ar"]]
    og, ot, oa = F.gnews, F.translate_ar_en, sys.argv
    F.gnews, F.translate_ar_en = fake, translate
    out = os.path.join(tempfile.mkdtemp(), "h.json")
    sys.argv = ["x", "--ticker", ticker, "--out", out]
    try:
        F.main()
    finally:
        F.gnews, F.translate_ar_en, sys.argv = og, ot, oa
    return json.load(open(out)), seen_days


three_ar = ["خبر أول عن الشركة", "خبر ثان عن الشركة", "خبر ثالث عن الشركة"]
calls = []
def tr_fail_30(t):
    calls.append(t)
    return None if t in three_ar else "EN:" + t
scored, days_seen = run_days("POUL.CA", {30: three_ar, 90: three_ar + ["English headline one", "English headline two",
                                                                      "English headline three"]}, tr_fail_30)
check("1017b F2: 3 Arabic headlines at 30d that all fail translation widen to 90d", 90 in days_seen, str(days_seen))
check("1017b F2: the 90d English headlines are scored", len(scored) == 3 and all(x.startswith("English") for x in scored), str(scored))
check("1017b F2: a failed translation is not retried at 90d (cached)", sorted(calls) == sorted(three_ar), str(calls))
scored, days_seen = run_days("POUL.CA", {30: three_ar}, lambda t: "EN:" + t)
check("1017b F2: 3 translatable Arabic headlines do NOT widen", 90 not in days_seen and len(scored) == 3, str((days_seen, scored)))
scored, days_seen = run_days("POUL.CA", {30: three_ar[:2], 90: ["x one", "x two"]}, lambda t: "EN:" + t)
check("1017b F2: fewer than 3 scorable at 30d widens", 90 in days_seen, str(days_seen))
print("test_fetch_headlines: %d passed, %d failed" % (N["pass"], N["fail"]))
sys.exit(1 if N["fail"] else 0)
