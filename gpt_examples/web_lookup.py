"""
Live web facts for Claude: **Google Programmable Search** (when configured) is tried **first**,
then DuckDuckGo text search (ddgs), then DuckDuckGo instant-answer JSON. Optional **page fetch**
reads the top result sites so the model can brief the user from real page text.

- pip: `pip install ddgs` (or `duckduckgo-search`)
- **Google (recommended):** `KAMOUN_GOOGLE_CSE_API_KEY` + `KAMOUN_GOOGLE_CSE_CX` (engine at
  https://programmablesearchengine.google.com/ — enable “Search the entire web”; enable JSON API in Google Cloud)
- **More Google results:** `KAMOUN_GOOGLE_CSE_NUM` (default `10`, max 10 per request). `KAMOUN_GOOGLE_CSE_EXTRA_PAGE=0`
  limits to **one** CSE page (saves quota). Default extra page is **on**; use `KAMOUN_GOOGLE_CSE_MAX_PAGES` (default **5**,
  max **10**) for up to **50** hits (then trimmed by `KAMOUN_GOOGLE_CSE_MAX_RESULTS`, default **35**, max **50**).
- **Fuller / less filtered Google:** `KAMOUN_GOOGLE_CSE_SAFE=off` (default) — `active` / `high` / `medium` stricter. Optional
  `KAMOUN_GOOGLE_GL=us` (boost region). When Google returns few rows, **DuckDuckGo** rows are merged if
  `KAMOUN_WEB_GOOGLE_DD_MERGE=1` (default).
- **Prefer DuckDuckGo first** (legacy order): `KAMOUN_WEB_DD_FIRST=1`
- **Fetch page text** from top URLs: `KAMOUN_WEB_FETCH_PAGES` (default `4`, max `6`, `0` = off). Larger excerpts:
  `KAMOUN_WEB_PAGE_EXCERPT_CHARS` (default `4200`), `KAMOUN_WEB_PAGE_MAX_BYTES` (default `120000`).
- **Snippet length** passed to the model: `KAMOUN_WEB_SNIPPET_CHARS` (default `720`).
- Force web on every message: `KAMOUN_WEB_SEARCH_FORCE=1`
- Disable all: `DISABLE_WEB_SEARCH=1`
"""
import html as html_mod
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

# Google Web STT often confuses similar-sounding words (no custom vocabulary on free API).
# Fix obvious homophones before building the DDG query so "look up Rafik" does not search "traffic torture".


def _build_stt_phrase_fixes():
    out = []
    raw = (os.environ.get("KAMOUN_STT_PHRASE_FIXES") or "").strip()
    # Optional: "traffic torture=>Rafik Tartour;foo=>bar" (semicolon-separated)
    if raw:
        for part in raw.split(";"):
            part = part.strip()
            if "=>" not in part:
                continue
            a, b = part.split("=>", 1)
            a, b = a.strip(), b.strip()
            if len(a) >= 2 and len(b) >= 1:
                try:
                    out.append((re.compile(re.escape(a), re.I), b))
                except re.error:
                    pass
    out.extend(
        [
            (re.compile(r"\btraffic\s+torture\b", re.I), "Rafik Tartour"),
            (re.compile(r"\btraff?ic\s+tartou?r?\b", re.I), "Rafik Tartour"),
            (re.compile(r"\bgraphic\s+tartar\b", re.I), "Rafik Tartour"),
            (re.compile(r"\broughly\s+tartour\b", re.I), "Rafik Tartour"),
            (re.compile(r"\brafik\s+torture\b", re.I), "Rafik Tartour"),
            (re.compile(r"\braffic\s+kartou?r?\b", re.I), "Rafik Tartour"),
            # Google STT often garbles "avoid" / "obstacle(s)"; normalize before command parsing.
            (re.compile(r"\bavoideing\b", re.I), "avoiding"),
            (re.compile(r"\bavoide\b", re.I), "avoid"),
            (re.compile(r"\bavoides\b", re.I), "avoids"),
            (re.compile(r"\ba\s+void(\s+)(?=(obst|ultr|sonar|the\s+ultra|the\s+obst|walls?|bump|things?))", re.I), r"avoid\1"),
            (re.compile(r"\bobsticles\b", re.I), "obstacles"),
            (re.compile(r"\bobsticle\b", re.I), "obstacle"),
            (re.compile(r"\bobstcules\b", re.I), "obstacles"),
            (re.compile(r"\bobstcule\b", re.I), "obstacle"),
            (re.compile(r"\bobstackles\b", re.I), "obstacles"),
            (re.compile(r"\bobstackle\b", re.I), "obstacle"),
            (re.compile(r"\bobbstacles\b", re.I), "obstacles"),
            (re.compile(r"\bobbstacle\b", re.I), "obstacle"),
            (re.compile(r"\bobsticales\b", re.I), "obstacles"),
            (re.compile(r"\bobsticale\b", re.I), "obstacle"),
            (re.compile(r"\bobsticl\b", re.I), "obstacle"),  # e.g. STT drops E before L
            (re.compile(r"\bavoidness\b", re.I), "avoidance"),
            (re.compile(r"\bavoidanse\b", re.I), "avoidance"),
            (re.compile(r"\bobsticls\b", re.I), "obstacles"),
            # "Let's dance" is often written as "less dance" / "lets dents" by Google STT.
            (re.compile(r"\bless\s+dance\b", re.I), "lets dance"),
            (re.compile(r"\bles\s+dance\b", re.I), "lets dance"),
            (re.compile(r"\b(?:let'?\s*s?|let us|lets|less)\s+(dents|dants|bance|dence|dancing|danced)\b", re.I), "lets dance"),
            (re.compile(r"\bfollowmee+\b", re.I), "follow me"),
        ]
    )
    return out


_STT_PHRASE_FIXES = _build_stt_phrase_fixes()


def fix_common_stt_mishearings(text: str) -> str:
    """Apply regex fixes to mic transcription before the model, web search, and history."""
    if not text or not isinstance(text, str):
        return text
    s = text
    for pat, rep in _STT_PHRASE_FIXES:
        s = pat.sub(rep, s)
    return s


def wants_web_search(text: str) -> bool:
    if not text or (os.environ.get("DISABLE_WEB_SEARCH") or "").strip().lower() in ("1", "true", "yes", "on"):
        return False
    if (os.environ.get("KAMOUN_WEB_SEARCH_FORCE") or "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    t = text.lower()

    phrase_triggers = (
        "look up ",
        "look up the",
        "lookup ",
        "look up online",
        "google ",
        "google it",
        "google for",
        "search the web",
        "search for ",
        "search online",
        "look it up online",
        "what's the latest",
        "what is the latest",
        "find online",
        "web search",
        "check online",
        "check the website",
        "check their website",
        "check this website",
        "visit the website",
        "visit their site",
        "read the website",
        "read the site",
        "on their website",
        "official website",
        "according to the website",
        "what's on the website",
        "what is on the website",
        "from the website",
        "from the site ",
        "browse the",
        "who won ",
        "current price",
        "news about",
        "what happened today",
        "tell me about the news",
        "look this up",
        "tell me about ",
        "can you search",
        "can you google",
        "could you search",
        "could you google",
        "please search",
        "please google",
        "duckduck",
        "search google",
        "on the internet",
        "internet for",
        "browse for",
    )
    if any(x in t for x in phrase_triggers):
        return True

    # "Google <topic>" without requiring trailing space patterns from phrase list
    if re.search(r"\bgoogle\s+\S", t):
        return True
    if re.search(r"\b(lookup|look\s+up|search)\s+(the\s+)?(latest|news|price|weather|score)\b", t):
        return True
    if re.search(r"\b(what'?s\s+trending|headlines|breaking\s+news|current\s+events)\b", t):
        return True

    # People / identity lookups (e.g. "who is Rafik Tartour", "biography of …")
    if re.search(
        r"\b(who is|who're|who's|who was|who were|who are|biography of|bio of|full name of|"
        r"what happened to|where is|where does \w+ live|how old is)\b",
        t,
    ):
        return True

    deep = (
        "everything about ",
        "everything you know about ",
        "tell me everything",
        "all about ",
        "all the important",
        "all the key ",
        "full briefing",
        "comprehensive ",
        "deep dive",
        "what can you find about ",
        "search thoroughly",
        "google everything",
    )
    if any(x in t for x in deep):
        return True
    if re.search(
        r"\b(everything (you )?can find|as much (information|info|detail) as|most important (facts|things|points))\b",
        t,
    ):
        return True

    # Weather / forecast (very common — was missing before)
    if re.search(
        r"\b(weather|forecast|temperature|rain|snow|wind chill|humid|storm|hurricane|tornado|celsius|fahrenheit|°f|°c)\b",
        t,
    ):
        return True
    if re.search(r"\b(is it (going to )?rain|will it rain|how hot|how cold)\b", t):
        return True

    # Time-sensitive / factual lookups
    if re.search(
        r"\b(stock price|share price|exchange rate|bitcoin|crypto|nba|nfl|score(s)?|election|who is the president)\b",
        t,
    ):
        return True

    # “What’s X today / right now” often needs fresh data
    if re.search(r"\b(right now|as of today|today's|this morning|tonight)\b", t) and re.search(
        r"\b(what|how|who|when|where|why|price|cost|status)\b", t
    ):
        return True

    return False


def wants_deep_web_briefing(text: str) -> bool:
    """True when the user asked for a thorough rundown (longer model briefing, use all snippets/excerpts)."""
    if not text or not isinstance(text, str):
        return False
    t = text.lower()
    if re.search(
        r"\b(everything (you )?can find|tell me (all|everything)|all the (important|main|key)|"
        r"full (picture|briefing|report)|comprehensive|deep dive|as much (info|information) as)\b",
        t,
    ):
        return True
    if any(
        p in t
        for p in (
            "everything about ",
            "everything you know about ",
            "what can you find about ",
            "search thoroughly",
            "google everything",
            "brief me on ",
            "brief me everything",
            "summarize everything",
        )
    ):
        return True
    return False


def _search_query_from_user(user_text: str) -> str:
    """Strip polite / wrapper phrases so DuckDuckGo gets a tighter query."""
    t = (user_text or "").strip()
    if not t:
        return ""
    low = t.lower()
    strip_prefixes = (
        "please ",
        "can you ",
        "could you ",
        "will you ",
        "i want you to ",
        "i need you to ",
        "google ",
        "google for me ",
        "search the web for ",
        "search online for ",
        "search for ",
        "look up ",
        "look up the ",
        "look on the internet for ",
        "find online ",
        "web search for ",
        "check the website for ",
        "check their website for ",
        "check this website for ",
        "visit the website ",
        "read the website ",
        "tell me ",
        "tell me about ",
        "tell me everything about ",
        "what is the ",
        "what's the ",
        "what is ",
        "what's ",
        "who is ",
        "who's ",
        "who are ",
        "who was ",
        "who were ",
        "biography of ",
        "bio of ",
        "everything about ",
        "everything you know about ",
        "what do you know about ",
        "information about ",
        "facts about ",
    )
    for p in strip_prefixes:
        if low.startswith(p):
            t = t[len(p) :].strip()
            low = t.lower()
    return t.strip()[:400] or (user_text or "").strip()[:500]


def _instant_answer_rows(query: str) -> list:
    """
    DuckDuckGo JSON API (official, no pip). Good when ddgs.text() returns [] on Pi / strict DNS.
    """
    q = (query or "").strip()[:400]
    if not q:
        return []
    url = "https://api.duckduckgo.com/?" + urllib.parse.urlencode(
        {"q": q, "format": "json", "no_html": "1", "skip_disambig": "1"}
    )
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; KamounBot/1.1; +local)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=16) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, ValueError):
        return []
    out = []
    ans = (data.get("Answer") or "").strip()
    if ans:
        out.append({"title": "Instant answer", "body": ans[:900], "href": ""})
    abst = (data.get("AbstractText") or "").strip()
    if abst:
        out.append(
            {
                "title": (data.get("Heading") or "Summary")[:160],
                "body": abst[:900],
                "href": (data.get("AbstractURL") or "")[:220],
            }
        )
    for rt in (data.get("RelatedTopics") or [])[:6]:
        if isinstance(rt, dict) and rt.get("Text"):
            out.append(
                {
                    "title": "",
                    "body": (rt.get("Text") or "")[:520],
                    "href": (rt.get("FirstURL") or "")[:220],
                }
            )
    return out


def _google_cse_configured() -> bool:
    key = (os.environ.get("KAMOUN_GOOGLE_CSE_API_KEY") or os.environ.get("GOOGLE_CSE_API_KEY") or "").strip()
    cx = (
        (os.environ.get("KAMOUN_GOOGLE_CSE_CX") or os.environ.get("GOOGLE_CSE_CX") or os.environ.get("GOOGLE_CSE_ID") or "")
        .strip()
    )
    return bool(key and cx)


def _ddg_first() -> bool:
    """Legacy: run DuckDuckGo text search before Google CSE."""
    return (os.environ.get("KAMOUN_WEB_DD_FIRST") or "").strip().lower() in ("1", "true", "yes", "on")


def _blocked_hostname(host: str) -> bool:
    """Block obvious local / private targets for URL fetch (SSRF hardening)."""
    if not host:
        return True
    h = (host or "").lower().rstrip(".")
    if h == "localhost" or h.endswith(".localhost") or h.endswith(".local"):
        return True
    if h in ("metadata.google.internal", "0.0.0.0", "[::1]", "::1"):
        return True
    if h.startswith("127."):
        return True
    if h.startswith("10."):
        return True
    if h.startswith("192.168."):
        return True
    if h.startswith("169.254."):
        return True
    if h.startswith("172."):
        parts = h.split(".")
        if len(parts) >= 2:
            try:
                seg = int(parts[1])
                if 16 <= seg <= 31:
                    return True
            except ValueError:
                pass
    return False


def _html_to_plain(html: str, max_len: int) -> str:
    if not html:
        return ""
    t = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", html)
    t = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", t)
    t = re.sub(r"(?is)<noscript[^>]*>.*?</noscript>", " ", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html_mod.unescape(t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:max_len] if max_len > 0 else t


def _web_page_excerpt_limits() -> tuple:
    """(max_bytes, max_chars) for HTML excerpt extraction."""
    try:
        mb = int((os.environ.get("KAMOUN_WEB_PAGE_MAX_BYTES") or "120000").strip())
    except ValueError:
        mb = 120_000
    mb = max(24_000, min(250_000, mb))
    try:
        mc = int((os.environ.get("KAMOUN_WEB_PAGE_EXCERPT_CHARS") or "4200").strip())
    except ValueError:
        mc = 4200
    mc = max(1200, min(12_000, mc))
    return mb, mc


def _fetch_page_excerpt(url: str, max_bytes: int = None, max_chars: int = None) -> str:
    """GET one http(s) page and return a short plain-text excerpt. Empty string on failure."""
    mb_d, mc_d = _web_page_excerpt_limits()
    if max_bytes is None:
        max_bytes = mb_d
    if max_chars is None:
        max_chars = mc_d
    try:
        p = urllib.parse.urlparse(url)
        if p.scheme not in ("http", "https") or not p.netloc:
            return ""
        host = p.hostname
        if not host or _blocked_hostname(host):
            return ""
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; KamounBot/1.4; summary-research)"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=14) as resp:
            ct = (resp.headers.get("Content-Type") or "").lower()
            if "html" not in ct and "text/plain" not in ct and "application/xhtml" not in ct and "text/" not in ct:
                return ""
            chunk = resp.read(max_bytes + 1)
            if len(chunk) > max_bytes:
                chunk = chunk[:max_bytes]
        raw = chunk.decode("utf-8", errors="replace")
    except Exception as e:
        print(f"[web_lookup] page fetch failed {url[:80]!r}: {e}")
        return ""
    return _html_to_plain(raw, max_chars)


def _web_fetch_pages_limit() -> int:
    try:
        n = int((os.environ.get("KAMOUN_WEB_FETCH_PAGES") or "4").strip())
    except ValueError:
        n = 4
    return max(0, min(6, n))


def _collect_result_urls(rows: list, limit: int) -> list:
    seen = set()
    out = []
    for r in rows or []:
        if len(out) >= limit:
            break
        href = (r.get("href") or r.get("url") or r.get("link") or "").strip()
        if not href or not href.startswith("http"):
            continue
        if href in seen:
            continue
        seen.add(href)
        out.append(href)
    return out


def _page_excerpt_lines(rows: list) -> list:
    """Build extra lines: short plain text from top result pages."""
    lim = _web_fetch_pages_limit()
    if lim <= 0 or not rows:
        return []
    urls = _collect_result_urls(rows, lim)
    lines = []
    for u in urls:
        ex = _fetch_page_excerpt(u)
        if not ex:
            continue
        host = (urllib.parse.urlparse(u).hostname or u)[:120]
        lines.append(f"[Page excerpt — {host}]: {ex}")
        print(f"[web_lookup] fetched page excerpt len={len(ex)} url={u[:100]!r}")
    return lines


def _google_cse_num_per_request() -> int:
    try:
        return max(1, min(10, int((os.environ.get("KAMOUN_GOOGLE_CSE_NUM") or "10").strip())))
    except ValueError:
        return 10


def _google_cse_extra_page() -> bool:
    """If false, only the first CSE page is fetched (``num`` results). If true, up to ``KAMOUN_GOOGLE_CSE_MAX_PAGES`` pages."""
    return (os.environ.get("KAMOUN_GOOGLE_CSE_EXTRA_PAGE") or "1").strip().lower() in ("1", "true", "yes", "on")


def _google_cse_max_pages() -> int:
    """How many CSE pages (10 results each) to request when extra pages are enabled."""
    if not _google_cse_extra_page():
        return 1
    try:
        n = int((os.environ.get("KAMOUN_GOOGLE_CSE_MAX_PAGES") or "5").strip())
    except ValueError:
        n = 5
    return max(1, min(10, n))


def _google_cse_safe() -> str:
    """CSE ``safe`` parameter: ``off`` (default) for broad web; ``high`` / ``medium`` / ``active`` stricter."""
    v = (os.environ.get("KAMOUN_GOOGLE_CSE_SAFE") or "off").strip().lower()
    if v in ("off", "active", "high", "medium"):
        return v
    return "off"


def _google_cse_gl() -> str:
    """Optional ``gl`` country boost (e.g. ``us``). Empty = omit."""
    return (os.environ.get("KAMOUN_GOOGLE_GL") or "").strip().lower()[:8]


def _google_cse_hl() -> str:
    hl = (os.environ.get("KAMOUN_GOOGLE_CSE_HL") or "en").strip()[:12]
    return hl if hl else "en"


def _google_cse_fetch_rows(query: str, max_n: int = None) -> list:
    """
    Google Programmable Search Engine (Custom Search JSON API).
    Env: KAMOUN_GOOGLE_CSE_API_KEY (or GOOGLE_CSE_API_KEY) + KAMOUN_GOOGLE_CSE_CX (or GOOGLE_CSE_CX / GOOGLE_CSE_ID).
    Optional: KAMOUN_GOOGLE_CSE_NUM (1–10, default 10), KAMOUN_GOOGLE_CSE_EXTRA_PAGE (0/1, default 1),
    KAMOUN_GOOGLE_CSE_HL (interface language, default en).
    """
    key = (os.environ.get("KAMOUN_GOOGLE_CSE_API_KEY") or os.environ.get("GOOGLE_CSE_API_KEY") or "").strip()
    cx = (
        (os.environ.get("KAMOUN_GOOGLE_CSE_CX") or os.environ.get("GOOGLE_CSE_CX") or os.environ.get("GOOGLE_CSE_ID") or "")
        .strip()
    )
    if not key or not cx:
        return []
    q = (query or "").strip()[:400]
    if not q:
        return []
    num = max_n if max_n is not None else _google_cse_num_per_request()
    num = max(1, min(10, int(num)))
    hl = _google_cse_hl()
    safe = _google_cse_safe()
    gl = _google_cse_gl()

    def _one_request(start_idx: int) -> list:
        params = {
            "key": key,
            "cx": cx,
            "q": q,
            "num": str(num),
            "hl": hl,
            "start": str(start_idx),
            "safe": safe,
        }
        if gl:
            params["gl"] = gl
        url = "https://www.googleapis.com/customsearch/v1?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; KamounBot/1.3; +local)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=26) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
        except Exception as e:
            print(f"[web_lookup] Google CSE request failed (start={start_idx}): {e}")
            return []
        err = data.get("error")
        if err:
            print(f"[web_lookup] Google CSE API error: {err}")
            return []
        return data.get("items") or []

    try:
        snip_cap = int((os.environ.get("KAMOUN_WEB_SNIPPET_CHARS") or "720").strip())
    except ValueError:
        snip_cap = 720
    snip_cap = max(200, min(2000, snip_cap))

    try:
        cap = int((os.environ.get("KAMOUN_GOOGLE_CSE_MAX_RESULTS") or "35").strip())
    except ValueError:
        cap = 35
    cap = max(5, min(50, cap))

    seen_href = set()
    rows = []
    start_idx = 1
    max_pages = _google_cse_max_pages()
    for page_i in range(max_pages):
        items = _one_request(start_idx)
        if not items:
            break
        for it in items:
            if not isinstance(it, dict):
                continue
            title = (it.get("title") or "")[:220]
            body = (it.get("snippet") or "")[:snip_cap]
            href = (it.get("link") or "")[:220]
            if not href or href in seen_href:
                continue
            if title or body:
                seen_href.add(href)
                rows.append({"title": title, "body": body, "href": href})
                if len(rows) >= cap:
                    break
        if len(rows) >= cap:
            break
        if len(items) < num:
            break
        if page_i + 1 >= max_pages:
            break
        start_idx += len(items)
    return rows[:cap]


def _google_dd_merge_enabled() -> bool:
    return (os.environ.get("KAMOUN_WEB_GOOGLE_DD_MERGE") or "1").strip().lower() not in ("0", "false", "no", "off")


def _ddg_text_rows(q: str, DDGS, max_results: int = 8) -> list:
    """Return normalized snippet rows from DDG text search, or []."""
    rows = []
    timelimit = None
    ql = (q or "").lower()
    if any(w in ql for w in ("weather", "forecast", "news", "today", "tonight", "score", "election")):
        timelimit = "d"
    attempts = [
        dict(max_results=max_results, safesearch="off"),
        dict(max_results=max_results, safesearch="moderate"),
        dict(max_results=max_results, safesearch="off", region="us-en"),
        dict(max_results=max_results, safesearch="moderate", region="wt-wt"),
    ]
    for extra in attempts:
        try:
            kw = dict(extra)
            if timelimit:
                kw["timelimit"] = timelimit
            rows = list(DDGS.text(q, **kw))
        except TypeError:
            kw.pop("timelimit", None)
            try:
                rows = list(DDGS.text(q, **kw))
            except Exception:
                rows = []
        except Exception:
            rows = []
        if rows:
            break
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        title = (r.get("title") or "")[:220]
        body = (r.get("body") or "")[:900]
        href = (r.get("href") or r.get("url") or "")[:220]
        if href.startswith("http") and (title or body):
            out.append({"title": title, "body": body, "href": href})
    return out


def augment_user_message_with_web(user_text: str) -> str:
    """If the utterance should use live web data, append search snippets for Claude."""
    user_text = fix_common_stt_mishearings(user_text)
    if not wants_web_search(user_text):
        return user_text

    q = _search_query_from_user(user_text)
    if not q:
        q = user_text.strip()[:500]

    rows = []
    source = ""
    last_err = None
    DDGS = None
    try:
        try:
            from ddgs import DDGS as _DDGS  # type: ignore

            DDGS = _DDGS
        except ImportError:
            try:
                from duckduckgo_search import DDGS as _DDGS  # type: ignore

                DDGS = _DDGS
            except ImportError:
                DDGS = None
    except Exception:
        DDGS = None

    use_google_first = _google_cse_configured() and not _ddg_first()
    merged_ddg = False
    if use_google_first:
        g_rows = _google_cse_fetch_rows(q)
        if g_rows:
            rows = g_rows
            source = "google_cse"
            print(f"[web_lookup] Google CSE (first) query={q!r} snippets={len(rows)}")
        try:
            merge_need = int((os.environ.get("KAMOUN_WEB_GOOGLE_DD_MERGE_MIN_ROWS") or "6").strip())
        except ValueError:
            merge_need = 6
        merge_need = max(3, min(20, merge_need))
        if (
            DDGS is not None
            and _google_dd_merge_enabled()
            and rows
            and len(rows) < merge_need
        ):
            try:
                ddgs_m = DDGS()
                add = _ddg_text_rows(q, ddgs_m, max_results=10)
                seen_h = {((r.get("href") or r.get("url") or "").strip()) for r in rows}
                n0 = len(rows)
                for r in add:
                    h = (r.get("href") or "").strip()
                    if not h or h in seen_h:
                        continue
                    seen_h.add(h)
                    rows.append(r)
                if len(rows) > n0:
                    merged_ddg = True
                    print(f"[web_lookup] merged DuckDuckGo (+{len(rows) - n0} rows) for fuller context")
            except Exception as e:
                last_err = last_err or e

    if DDGS is not None and not rows:
        timelimit = None
        ql = q.lower()
        if any(w in ql for w in ("weather", "forecast", "news", "today", "tonight", "score", "election")):
            timelimit = "d"
        try:
            ddgs = DDGS()
            attempts = [
                dict(max_results=10, safesearch="moderate"),
                dict(max_results=10, safesearch="off"),
                dict(max_results=10, safesearch="moderate", region="us-en"),
                dict(max_results=10, safesearch="moderate", region="wt-wt"),
            ]
            for extra in attempts:
                try:
                    kw = dict(extra)
                    if timelimit:
                        kw["timelimit"] = timelimit
                    rows = list(ddgs.text(q, **kw))
                except TypeError:
                    kw.pop("timelimit", None)
                    try:
                        rows = list(ddgs.text(q, **kw))
                    except Exception as e:
                        last_err = e
                        rows = []
                except Exception as e:
                    last_err = e
                    rows = []
                if rows:
                    source = "ddg"
                    break
            if not rows and timelimit:
                try:
                    rows = list(ddgs.text(q, max_results=10, safesearch="moderate"))
                    if rows:
                        source = "ddg"
                except Exception as e:
                    last_err = e
                    rows = []
        except Exception as e:
            last_err = e
            rows = []

    if not rows and not use_google_first:
        g_rows = _google_cse_fetch_rows(q)
        if g_rows:
            rows = g_rows
            source = "google_cse"
            print(f"[web_lookup] Google CSE query={q!r} snippets={len(rows)}")

    if not rows:
        rows = _instant_answer_rows(q)
        if rows:
            source = source or "ddg_instant"
            print(f"[web_lookup] instant-answer fallback snippets={len(rows)}")

    if not rows:
        hint = f" ({last_err})" if last_err else ""
        extra = ""
        if DDGS is None:
            extra = " Install: `pip install ddgs` (or duckduckgo-search). "
        if not (
            (os.environ.get("KAMOUN_GOOGLE_CSE_API_KEY") or os.environ.get("GOOGLE_CSE_API_KEY") or "").strip()
            and (
                os.environ.get("KAMOUN_GOOGLE_CSE_CX")
                or os.environ.get("GOOGLE_CSE_CX")
                or os.environ.get("GOOGLE_CSE_ID")
                or ""
            ).strip()
        ):
            extra += (
                "For reliable **Google-indexed** snippets set `KAMOUN_GOOGLE_CSE_API_KEY` and "
                "`KAMOUN_GOOGLE_CSE_CX` (Programmable Search Engine + JSON API). "
            )
        extra += (
            "Optional: `KAMOUN_WEB_SEARCH_FORCE=1` runs lookup on every message. "
            "`KAMOUN_WEB_FETCH_PAGES=0` skips opening result pages for extra context."
        )
        return user_text + f"\n\n[Web search returned no snippets{hint}. {extra}]"

    backend = (
        "DuckDuckGo"
        if source == "ddg"
        else "Google Custom Search + DuckDuckGo"
        if source == "google_cse" and merged_ddg
        else "Google Custom Search"
        if source == "google_cse"
        else "DuckDuckGo instant answer"
    )
    print(f"[web_lookup] query={q!r} backend={backend} snippets={len(rows)}")

    deep = wants_deep_web_briefing(user_text)
    if deep:
        lines = [
            "[Web search results — backend: "
            + backend
            + ". **Give a thorough spoken briefing** from the material below: combine **all** distinct useful facts across snippets"
            + (" and page excerpts" if _web_fetch_pages_limit() > 0 else "")
            + ". Structure as: (1) clear direct answer, (2) key entities / timeline / roles / numbers, (3) other important angles if different results add them. "
            "If sources conflict, say so briefly and which side is better supported. Do **not** read URLs aloud or invent facts not present below.]"
        ]
    else:
        lines = [
            "[Web search results — backend: "
            + backend
            + ". **Brief the user** on what they asked: lead with the direct answer in one or two short sentences, then the most important supporting facts from snippets"
            + (" and page excerpts below" if _web_fetch_pages_limit() > 0 else "")
            + ". Do not read URLs aloud. If an excerpt disagrees with a snippet, trust the excerpt for that page and say so briefly if needed.]"
        ]
    try:
        row_snip = int((os.environ.get("KAMOUN_WEB_SNIPPET_CHARS") or "720").strip())
    except ValueError:
        row_snip = 720
    row_snip = max(200, min(2000, row_snip))
    for r in rows:
        title = (r.get("title") or "").strip()
        body = (r.get("body") or "")[:row_snip]
        href = (r.get("href") or r.get("url") or r.get("link") or "")[:160]
        if title or body:
            lines.append(f"- {title}: {body} ({href})")
    fetch_lines = _page_excerpt_lines(rows)
    if fetch_lines:
        lines.append("[Live page excerpts — text taken from the result pages; use with snippets.]")
        lines.extend(fetch_lines)
    return user_text + "\n\n" + "\n".join(lines)
