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
# Company names for the EGX universe. Arabic + English names verified
# against EGX disclosure headers as republished by Mubasher/FoudaLens
# (borsagator evaluation/top30_manifest.json and worker/egx_harvest.py
# EGX_COMPANIES, INS-PARALLEL-001 T1/T2, 2026-11-26). Entries with only
# an English name: the Arabic legal name is not yet verified — never
# guess one. The Arabic name is queried in the Arabic locale: for
# thinly covered names the bare EGX code returns nothing at all, which
# is what made ATQA/MPCO/OCDI/OLFI/MTIE fail with "no English
# headlines" in the 2026-11-29 digest.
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
    "ACGC.CA": {"ar": "العربية لحليج الأقطان", "en": "Arab Cotton Ginning"},
    "ADIB.CA": {"ar": "مصرف أبو ظبى الاسلامى - مصر", "en": "Abu Dhabi Islamic Bank- Egypt"},
    "ARCC.CA": {"ar": "العربية للاسمنت", "en": "Arabian Cement Company"},
    "ATQA.CA": {"ar": "مصر الوطنية للصلب - عتاقة", "en": "Misr National Steel - Ataqa"},
    "CIRA.CA": {"en": "Cairo for Investment and Real Estate Development - Seera Education"},
    "CLHO.CA": {"en": "Cleopatra Hospital Company"},
    "EFID.CA": {"ar": "ايديتا للصناعات الغذائية", "en": "Edita Food Industries S.A.E"},
    "EFIH.CA": {"ar": "اي فاينانس للاستثمارات المالية والرقمية", "en": "E-Finance For Digital and Financial Investements SAE"},
    "EGAL.CA": {"ar": "مصر للالومنيوم", "en": "Egypt Aluminum"},
    "EGAS.CA": {"ar": "غاز مصر", "en": "Natural Gas & Mining Project (Egypt Gas)"},
    "ETRS.CA": {"ar": "المصرية لخدمات النقل والتجارة ايجيترانس نوسكو", "en": "Egyptian Transport and Commercial Services Company S.A.E."},
    "FAIT.CA": {"ar": "بنك فيصل الاسلامي المصري", "en": "Faisal Islamic Bank of Egypt (S.A.E.)"},
    "FAITA.CA": {"en": "Faisal Islamic Bank of Egypt - In US Dollars"},
    "GOUR.CA": {"en": "Gourmet Egypt.Com Foods"},
    "ICFC.CA": {"en": "International Company For Fertilizers & Chemicals"},
    "IFAP.CA": {"ar": "الدوليه للمحاصيل الزراعيه", "en": "International Co for Agricultural Corps SAE"},
    "ISPH.CA": {"ar": "ابن سينا فارما", "en": "Ibnsina Pharma"},
    "JUFO.CA": {"ar": "جهينة للصناعات الغذائية", "en": "Juhayna Food Industries"},
    "LCSW.CA": {"en": "Lecico Egypt"},
    "MASR.CA": {"ar": "مدينة مصر للاسكان والتعمير", "en": "Medinet MASR Housing"},
    "MCQE.CA": {"ar": "مصر للاسمنت - قنا", "en": "Misr Cement (Qena)"},
    "MPCO.CA": {"ar": "المنصورة للدواجن", "en": "Mansourah Poultry"},
    "MTIE.CA": {"ar": "ام.ام جروب للصناعة والتجارة العالمية", "en": "MM Group Industrial & International Trade (In Kind)"},
    "OCDI.CA": {"ar": "السادس من اكتوبر للتنميه والاستثمار (سوديك)", "en": "Six of October Development and Investment"},
    "OLFI.CA": {"en": "Obour Land For Food Industries"},
    "ORAS.CA": {"ar": "اوراسكوم كونستراكشون بي ال سي", "en": "Orascom Construction PLC"},
    "ORHD.CA": {"ar": "اوراسكوم للتنمية مصر", "en": "Orascom for Hotels and Development S.A.E."},
    "ORWE.CA": {"ar": "النساجون الشرقيون للسجاد", "en": "Oriental Weavers Company for Carpets S.A.E."},
    "PHDC.CA": {"ar": "بالم هيلز للتعمير", "en": "Palm Hills Development Company"},
    "RACC.CA": {"en": "Raya Customer Experience"},
    "RMDA.CA": {"ar": "العاشر من رمضان للصناعات الدوائية والمستحضرات تشخيصية-راميدا", "en": "Tenth Of Ramadan Pharmaceutical Industries & Diagnostic - Rameda"},
    "SAUD.CA": {"ar": "بنك البركة مصر", "en": "Al Baraka Bank Egypt"},
    "SKPC.CA": {"ar": "سيدى كرير للبتروكيماويات - سيدبك", "en": "Sidi Kerir Petrochemicals Co."},
}

# Words that name no particular company (1017): too common in EGX legal names
# to prove a headline is about this company.
GENERIC_AR = {"مصر", "مصري", "مصرية", "المصرية", "المصري", "شركة", "شركه", "القابضة", "القابضه",
              "للاستثمار", "والاستثمار", "للصناعات", "للصناعه", "والتنمية", "للتنمية", "بنك", "من", "في"}
GENERIC_EN = {"egypt", "egyptian", "company", "misr", "group", "industries", "holding", "bank",
              "stock", "development", "investment", "investments", "international", "financial",
              "food", "foods", "for", "and", "the", "of"}


# 1017b F1: short forms verified as distinctive for one company, so a headline
# that carries only the short form passes the short-form check. Seeded with
# OCDI.CA / SODIC (the brand name of the company, not a place). ATQA.CA is
# deliberately NOT here: its short form also names a district.
VERIFIED_SHORT = {"OCDI.CA": ("سوديك", "sodic")}


def _ar_stem(w):
    for p in ("وال", "لل", "ال", "ل", "و"):
        if w.startswith(p) and len(w) - len(p) >= 3:
            return w[len(p):]
    return w


def _ar_words(s):
    return [w for w in re.split(r"[^\u0600-\u06FFA-Za-z0-9]+", s or "") if w]


def distinctive_tokens(alias, ticker, short):
    """(arabic stems, english words, ticker code) that identify the company
    beyond the short-form query (1017). The short form itself, generic words
    and words shorter than 3 (Arabic) or 4 (English) letters never count,
    except a short form listed in VERIFIED_SHORT for this ticker (1017b F1)."""
    ar_full = alias.get("ar", "")
    short_stems = {_ar_stem(w) for w in _ar_words(short)}
    ar = set()
    for w in _ar_words(ar_full):
        if w in GENERIC_AR or _ar_stem(w) in {_ar_stem(g) for g in GENERIC_AR}:
            continue
        s = _ar_stem(w)
        if len(s) >= 3 and s not in short_stems:
            ar.add(s)
    en = {w.lower() for w in _ar_words(alias.get("en", ""))
          if w.isascii() and len(w) >= 4 and w.lower() not in GENERIC_EN
          and w.lower() not in {x.lower() for x in _ar_words(short) if x.isascii()}}
    for tok in VERIFIED_SHORT.get(ticker.upper(), ()):
        if tok.isascii():
            en.add(tok.lower())
        elif len(_ar_stem(tok)) >= 3:
            ar.add(_ar_stem(tok))
    return ar, en, ticker.split(".")[0].lower()


def short_form_relevant(title, alias, ticker, short):
    """1017: a headline found only through the SHORT-form query must also carry
    another distinctive token of the full legal name, the English alias or the
    ticker code. Full-name and English results never pass through this check."""
    ar, en, code = distinctive_tokens(alias, ticker, short)
    words = _ar_words(title)
    stems = {_ar_stem(w) for w in words}
    lower = {w.lower() for w in words}
    return bool(stems & ar) or bool(lower & en) or code in lower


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


def sortkey(it):
    try:
        return datetime.strptime(it["date"], "%a, %d %b %Y %H:%M:%S %Z")
    except Exception:
        return datetime.min.replace(tzinfo=timezone.utc)


def build_scored(items, max_n, tr):
    """Scored input in recency order: English originals as-is, Arabic headlines
    translated (capped by tr["left"] across calls; tr["cache"] holds results, a
    failure is cached as None); a failed translation falls back to the old
    behaviour for that headline, counted and skipped.
    Returns (scored, provenance, n_en, n_tr, n_ar_skip)."""
    scored, provenance, scored_keys = [], [], set()
    n_en = n_tr = n_ar_skip = 0
    for i in items:
        if len(scored) >= max_n:
            break
        title = i["title"]
        if not is_arabic(title):
            scored.append(title)
            scored_keys.add(title.strip().lower())
            provenance.append({"title": title, "lang": "en",
                               "translated": False, "text": title})
            n_en += 1
            continue
        if title in tr["cache"]:
            en_text = tr["cache"][title]
        elif tr["left"] > 0:
            tr["left"] -= 1
            en_text = translate_ar_en(title)
            tr["cache"][title] = en_text
        else:
            en_text = None
        if en_text and en_text.strip().lower() not in scored_keys:
            scored.append(en_text)
            scored_keys.add(en_text.strip().lower())
            provenance.append({"title": title, "lang": "ar",
                               "translated": True, "text": en_text})
            n_tr += 1
        else:
            n_ar_skip += 1
    return scored, provenance, n_en, n_tr, n_ar_skip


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
        if alias.get("ar"):
            queries.append((alias["ar"], "ar", "EG", None))
            # A long legal name can underperform as a query; when the
            # name carries a short form — "(سوديك)" or a trailing
            # "- عتاقة" — query that too.
            # 1017: results of a short-form query must pass short_form_relevant
            # (the 5th element is the short form; None for full-name queries).
            m = re.search(r"\(([^)]{3,})\)", alias["ar"])
            if m:
                queries.append((m.group(1), "ar", "EG", m.group(1)))
            else:
                tail = re.split(r"-\s*", alias["ar"])[-1].strip()
                if tail != alias["ar"] and len(tail) >= 4:
                    queries.append((tail, "ar", "EG", tail))
        if alias.get("en"):
            queries.append((alias["en"], "en", "US", None))
        queries.append((ticker + " stock", "en", "US", None))
        queries.append((ticker, "en", "US", None))
    else:
        bare = ticker.split(".")[0]
        queries.append((f"{bare} stock", "en", "US", None))
        queries.append((f"{bare} earnings", "en", "US", None))

    days = args.days
    items, seen = [], set()
    tr = {"cache": {}, "left": MAX_TRANSLATE}   # translations are shared by both passes
    scored, provenance, n_en, n_tr, n_ar_skip = [], [], 0, 0, 0
    for _ in range(2):  # widen the window once if English coverage is thin
        for q, lang, country, short in queries:
            try:
                got = gnews(q, lang, country, days)
            except Exception as e:
                print(f"WARN gnews failed ({q}): {e}", file=sys.stderr)
                continue
            for it in got:
                if short and not short_form_relevant(it["title"], alias, ticker, short):
                    continue
                key = re.sub(r"\s+", " ", re.sub(r" - [^-]+$", "", it["title"])).strip().lower()
                if key and key not in seen:
                    seen.add(key)
                    items.append(it)
        # 1017b F2: widen on the SCORABLE count after translation, not on the raw
        # item count: three Arabic headlines that all fail translation score nothing.
        items.sort(key=sortkey, reverse=True)
        scored, provenance, n_en, n_tr, n_ar_skip = build_scored(items, args.max, tr)
        if len(scored) >= 3 or days >= 90:
            break
        days = 90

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
