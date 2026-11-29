#!/usr/bin/env python3
"""Fetch LIVE headlines for a ticker (Google News RSS, free, no key) and
write the scoring input to a JSON list for sentiment scoring.

Shared by the fleet's sentiment runners so they always score the day's
actual coverage of the actual ticker — never a stored sample.

Arabic headlines are TRANSLATED to English and scored too (Muhammad's
standing decision, 2026-11-29): the sentiment models are English-only,
and skipping Arabic left thinly covered EGX names with no score at all.
Translation uses the free keyless Google Translate gtx endpoint,
scripted and deterministic. A headline whose translation fails is
counted and skipped, exactly as before — a translation outage can
never fail a run that would previously have succeeded. The fallback
ladder for Arabic is: (1) native Arabic scoring, once it proves
accuracy >= the translation path on the labelled eval set; (2) this
translation path; (3) skip. A sidecar report (<out>_report.json)
records per-headline provenance (original, language, translated text)
as the growing dataset for improving the native path.

Usage: python scripts/fetch_headlines.py --ticker POUL.CA --out headlines.json
"""
import argparse, json, re, sys, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import requests

UA = {"User-Agent": "Moos Labs research (moos@sherbeeny.com)"}
ALIASES = {
    "POUL.CA": {"ar": "القاهرة للدواجن", "en": "Cairo Poultry"},
    "COMI.CA": {"ar": "البنك التجاري الدولي", "en": "Commercial International Bank Egypt"},
    "ETEL.CA": {"ar": "المصرية للاتصالات", "en": "Telecom Egypt"},
    "HRHO.CA": {"ar": "إي إف جي هيرميس", "en": "EFG Hermes"},
    "TMGH.CA": {"ar": "طلعت مصطفى", "en": "Talaat Moustafa Group"},
    "SWDY.CA": {"ar": "السويدي إلكتريك", "en": "Elsewedy Electric"},
    "ESRS.CA": {"ar": "حديد عز", "en": "Ezz Steel"},
    "ABUK.CA": {"ar": "أبو قير للأسمدة", "en": "Abu Qir Fertilizers"},
    "AMOC.CA": {"ar": "الإسكندرية للزيوت المعدنية", "en": "AMOC Egypt"},
    "EKHO.CA": {"ar": "القابضة المصرية الكويتية", "en": "Egypt Kuwait Holding"},
}

GTX_URL = "https://translate.googleapis.com/translate_a/single"
MAX_TRANSLATE = 40        # per-run cap on translation calls
TRANSLATE_TIMEOUT = 10    # seconds per translation call


def is_arabic(t):
    return any("\u0600" <= ch <= "\u06FF" for ch in t or "")


def translate_ar_en(text):
    """Translate one Arabic headline to English via the free keyless
    Google Translate gtx endpoint. Returns the English text, or None
    on any failure (rate limit, timeout, bad payload, or output still
    Arabic) — the caller then falls back to skipping the headline."""
    try:
        r = requests.get(GTX_URL,
                         params={"client": "gtx", "sl": "ar", "tl": "en",
                                 "dt": "t", "q": text},
                         headers=UA, timeout=TRANSLATE_TIMEOUT)
        r.raise_for_status()
        data = r.json()
        out = "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
    except Exception:
        return None
    if not out or is_arabic(out):
        return None
    return out


def gnews(query, lang, country, days):
    q = f"{query} when:{days}d"
    url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q)
           + f"&hl={lang}&gl={country}&ceid={country}:{lang}")
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    out = []
    for it in ET.fromstring(r.content).iter("item"):
        out.append({"title": (it.findtext("title") or "").strip(),
                    "date": it.findtext("pubDate") or ""})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--out", default="headlines.json")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--max", type=int, default=40)
    args = ap.parse_args()

    ticker = args.ticker.upper()
    alias = ALIASES.get(ticker, {})
    queries = []
    if ticker.endswith(".CA"):
        if alias.get("en"):
            queries.append((alias["en"], "en", "US"))
        queries.append((ticker + " stock", "en", "US"))
        queries.append((ticker, "en", "US"))
    else:
        bare = ticker.split(".")[0]
        queries.append((f"{bare} stock", "en", "US"))
        queries.append((f"{bare} earnings", "en", "US"))

    days = args.days
    items, seen = [], set()
    for _ in range(2):  # widen the window once if English coverage is thin
        for q, lang, country in queries:
            try:
                got = gnews(q, lang, country, days)
            except Exception as e:
                print(f"WARN gnews failed ({q}): {e}", file=sys.stderr)
                continue
            for it in got:
                key = re.sub(r"\s+", " ", re.sub(r" - [^-]+$", "", it["title"])).strip().lower()
                if key and key not in seen:
                    seen.add(key)
                    items.append(it)
        en = [i for i in items if not is_arabic(i["title"])]
        if len(en) >= 3 or days >= 90:
            break
        days = 90

    def sortkey(it):
        try:
            return datetime.strptime(it["date"], "%a, %d %b %Y %H:%M:%S %Z")
        except Exception:
            return datetime.min.replace(tzinfo=timezone.utc)

    items.sort(key=sortkey, reverse=True)

    # Build the scored input in recency order: English originals as-is,
    # Arabic headlines translated (capped); a failed translation falls
    # back to the old behaviour for that headline — counted, skipped.
    scored, provenance, scored_keys = [], [], set()
    n_en = n_tr = n_ar_skip = 0
    translate_budget = MAX_TRANSLATE
    for i in items:
        if len(scored) >= args.max:
            break
        title = i["title"]
        if not is_arabic(title):
            scored.append(title)
            scored_keys.add(title.strip().lower())
            provenance.append({"title": title, "lang": "en",
                               "translated": False, "text": title})
            n_en += 1
            continue
        en_text = None
        if translate_budget > 0:
            translate_budget -= 1
            en_text = translate_ar_en(title)
        if en_text and en_text.strip().lower() not in scored_keys:
            scored.append(en_text)
            scored_keys.add(en_text.strip().lower())
            provenance.append({"title": title, "lang": "ar",
                               "translated": True, "text": en_text})
            n_tr += 1
        else:
            n_ar_skip += 1
    ar_total = sum(1 for i in items if is_arabic(i["title"]))

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(scored, f, ensure_ascii=False, indent=1)
    report_path = (args.out[:-5] + "_report.json" if args.out.endswith(".json")
                   else args.out + "_report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({"ticker": ticker, "window_days": days,
                   "english": n_en, "translated": n_tr,
                   "arabic_skipped": n_ar_skip, "arabic_total": ar_total,
                   "items": provenance}, f, ensure_ascii=False, indent=1)
    print(f"headlines: {len(scored)} scored-input ({n_en} English + "
          f"{n_tr} translated from Arabic), {n_ar_skip} Arabic skipped, "
          f"window {days}d, ticker {ticker}")
    if not scored:
        print("ERROR: no English headlines found for this ticker", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
