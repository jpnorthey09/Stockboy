#!/usr/bin/env python3
"""
stockboy_idea_finder.py
=======================

Generate a ranked shortlist of equities that match the preferences stored in
config.json.  Requires:

    pip install yfinance pandas python-dotenv requests openai
"""

from __future__ import annotations
import os, json, time, requests, sqlite3, hashlib, re
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET
try:
	from zoneinfo import ZoneInfo  # Python 3.9+
except Exception:
	ZoneInfo = None  # type: ignore
import threading
from dotenv import load_dotenv
import pandas as pd
import yfinance as yf
from openai import OpenAI
from datetime import datetime, date, timedelta

# --------------------------------------------------------------------------- #
# 0.  ENV & CONSTANTS
# --------------------------------------------------------------------------- #
# Prefer api_keys.env if present; fall back to .env
if os.path.exists("api_keys.env"):
    load_dotenv("api_keys.env", override=True)
else:
    load_dotenv()

FMP_KEY = os.getenv("FMP_API_KEY")
OPENAI_KEY = os.getenv("OPENAI_API_KEY")
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")
USER_AGENT = os.getenv("USER_AGENT", "Stockboy/1.0 (no-email@local)")
HTTP_TIMEOUT = int(os.getenv("HTTP_TIMEOUT", "15000"))
FETCH_GAP_MS = int(os.getenv("FETCH_GAP_MS", "300"))

# Watchlists
TICKERS_WATCH = [s.strip() for s in os.getenv("TICKERS", "").split(",") if s.strip()]
KEYWORDS_WATCH = [s.strip().lower() for s in os.getenv("KEYWORDS", "").split(",") if s.strip()]
PR_FEEDS = [s.strip() for s in os.getenv("PR_FEEDS", "").split(",") if s.strip()]
ASX_FEEDS = [s.strip() for s in os.getenv("ASX_FEEDS", "").split(",") if s.strip()]
ASX_JSON_ENDPOINTS = [s.strip() for s in os.getenv("ASX_JSON_ENDPOINTS", "").split(",") if s.strip()]
ASX_SYMBOLS = [s.strip() for s in os.getenv("ASX_SYMBOLS", "").split(",") if s.strip()]

if not FMP_KEY:
    raise RuntimeError("Missing API key. Set FMP_API_KEY in .env")

if not OPENAI_KEY:
    print("WARNING: OPENAI_API_KEY not set. AI analysis will be skipped.")

# Initialize OpenAI client if key is available
OPENAI_CLIENT = OpenAI(api_key=OPENAI_KEY) if OPENAI_KEY else None

# ----------------------------- simple cache -------------------------------- #
CACHE: dict[str, dict] = {}  # ram-only, clears on every run

# Rate limiting constants
FMP_RATE_LIMIT = 0.3  # seconds between FMP API calls
YFINANCE_RATE_LIMIT = 0.1  # seconds between yfinance calls

# Problematic tickers that fail yfinance downloads
PROBLEMATIC_TICKERS = {
    "WDCVV", "AZPN", "VIAC", "ATH", "MRO", "COG", "RE", "ABMD", "CEA"
}

# Analysis tracking
ANALYSIS_LOG = []  # Track complete analysis history

# HTTP session with UA
_HTTP_SESSION = requests.Session()
_HTTP_SESSION.headers.update({"User-Agent": USER_AGENT})

# ----------------------------- Event store --------------------------------- #
_DB_CONN: Optional[sqlite3.Connection] = None

def _get_db() -> sqlite3.Connection:
    global _DB_CONN
    if _DB_CONN is None:
        _DB_CONN = sqlite3.connect("events.db")
        # Legacy table (if present) is preserved. New unified schema below.
        _DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS catalyst_events (
                id TEXT PRIMARY KEY,
                native_id TEXT,
                source TEXT NOT NULL,
                symbol TEXT,
                title TEXT NOT NULL,
                summary TEXT,
                url TEXT,
                event_type TEXT,
                event_time TEXT,
                confidence REAL,
                tags TEXT,
                raw TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        _DB_CONN.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_catalyst_events_id ON catalyst_events(id)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_catalyst_events_time ON catalyst_events(event_time)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_catalyst_events_symbol ON catalyst_events(symbol)")
        # Optional companies table for improved symbol resolution
        _DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS companies (
                symbol TEXT PRIMARY KEY,
                cik TEXT,
                name TEXT,
                exchange TEXT
            )
            """
        )
        # Ingestion state for cursors/watermarks
        _DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS ingestion_state (
                source TEXT PRIMARY KEY,
                last_key TEXT,
                updated_at TEXT
            )
            """
        )
        # Health table for heartbeats/errors
        _DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS health (
                component TEXT PRIMARY KEY,
                last_heartbeat TEXT,
                last_error TEXT
            )
            """
        )
        # Optional enrichment table
        _DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS event_enrichment (
                event_id TEXT PRIMARY KEY,
                fetched_at TEXT,
                price REAL,
                currency TEXT
            )
            """
        )
        _DB_CONN.commit()
    return _DB_CONN

def _hash_id(parts: List[str]) -> str:
    h = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return f"e_{h[:16]}"

def _compute_event_id(source: str, native_id: str, event_time: str) -> str:
    base = f"{source}|{native_id}|{event_time}"
    return f"e_{hashlib.sha256(base.encode('utf-8')).hexdigest()}"

def _upsert_catalyst_event(ev: Dict) -> bool:
    conn = _get_db()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT OR IGNORE INTO catalyst_events
        (id, native_id, source, symbol, title, summary, url, event_type, event_time, confidence, tags, raw, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            ev.get("id"), ev.get("nativeId"), ev.get("source"), ev.get("symbol"), ev.get("title"), ev.get("summary"),
            ev.get("url"), ev.get("eventType"), ev.get("eventTime"), float(ev.get("confidence", 0.0)),
            json.dumps(ev.get("tags") or []), json.dumps(ev.get("raw")) if ev.get("raw") is not None else None,
            ev.get("createdAt") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        ),
    )
    conn.commit()
    inserted = cur.rowcount > 0
    if inserted:
        # Optional Slack alert
        _slack_notify({
            "source": ev.get("source"),
            "ticker": ev.get("symbol"),
            "title": ev.get("title"),
            "url": ev.get("url"),
            "ts": int(time.time()*1000)
        })
        # Update ingestion_state watermark
        try:
            conn.execute(
                "INSERT INTO ingestion_state(source,last_key,updated_at) VALUES(?,?,?) ON CONFLICT(source) DO UPDATE SET last_key=excluded.last_key, updated_at=excluded.updated_at",
                (ev.get("source"), ev.get("eventTime"), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            )
        except Exception:
            pass
        # Enrichment: attempt current price via yfinance if symbol resolvable
        try:
            yf_sym = _yf_symbol(ev.get("symbol")) if ev.get("symbol") else None
            if yf_sym:
                yftk = yf.Ticker(yf_sym)
                hist = yftk.history(period="1d")
                price = float(hist['Close'].iloc[-1]) if not hist.empty else None
                if price is not None:
                    conn.execute(
                        "INSERT OR REPLACE INTO event_enrichment(event_id,fetched_at,price,currency) VALUES(?,?,?,?)",
                        (ev.get("id"), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), price, "USD")
                    )
                    conn.commit()
        except Exception:
            pass
    return inserted

def _slack_notify(ev: Dict) -> None:
    if not SLACK_WEBHOOK_URL:
        return
    try:
        _HTTP_SESSION.post(
            SLACK_WEBHOOK_URL,
            json={
                "text": f"New {ev.get('source')} event{(' for ' + ev.get('ticker')) if ev.get('ticker') else ''}: {ev.get('title')}\n{ev.get('url') or ''}"
            },
            timeout=HTTP_TIMEOUT / 1000.0,
        )
    except Exception:
        pass

def _matches_watchlists(text: str) -> bool:
    t = text.lower()
    if any(k in t for k in KEYWORDS_WATCH):
        return True
    if any(tk.lower() in t for tk in TICKERS_WATCH):
        return True
    return False

def _load_symbol_aliases() -> Dict[str, List[str]]:
    # Optional JSON env: SYMBOL_ALIASES={"NASDAQ:MRNA":["Moderna","MRNA"], ...}
    try:
        data = os.getenv("SYMBOL_ALIASES")
        if data:
            parsed = json.loads(data)
            # ensure list values
            return {k: [str(x) for x in v] for k, v in parsed.items()}
    except Exception:
        pass
    # Fallback minimal map
    return {
        "NASDAQ:MRNA": ["Moderna", "MRNA"],
        "NYSE:BMY": ["Bristol Myers", "Bristol-Myers", "BMY"],
        "NASDAQ:TSLA": ["Tesla", "TSLA"],
    }

_SYMBOL_ALIASES = _load_symbol_aliases()

def _resolve_symbol(text: str) -> Tuple[Optional[str], bool]:
    """Resolve symbol from text using mapping first, then ticker regex."""
    lower_text = text.lower()
    # 1) explicit mapping table
    for sym, aliases in _SYMBOL_ALIASES.items():
        for alias in aliases:
            if alias.lower() in lower_text:
                return sym, True
    # 2) ticker regex match against watchlist
    for tk in TICKERS_WATCH:
        try:
            pattern = r"\b" + re.escape(tk).replace("\\:", ":") + r"\b"
            if re.search(pattern, text, flags=re.IGNORECASE):
                return tk, True
        except re.error:
            if tk.lower() in lower_text:
                return tk, False
    return None, False

def _keyword_tags(text: str) -> List[str]:
    t = text.lower()
    tags = [k for k in KEYWORDS_WATCH if k in t]
    return list(dict.fromkeys(tags))

def _keyword_density(text: str) -> float:
    t = text.lower()
    if not KEYWORDS_WATCH:
        return 0.0
    hits = sum(1 for k in KEYWORDS_WATCH if k in t)
    return hits / max(1, len(KEYWORDS_WATCH))

def _score_confidence(base: float, symbol_confident: bool, text: str) -> float:
    conf = base
    if symbol_confident:
        conf += 0.1
    if _keyword_density(text) >= 0.15:  # heuristic threshold
        conf += 0.1
    return max(0.0, min(1.0, conf))

def _yf_symbol(symbol: Optional[str]) -> Optional[str]:
    """Map unified symbol (e.g., ASX:CSL) to yfinance ticker (e.g., CSL.AX)."""
    if not symbol:
        return None
    try:
        if ':' in symbol:
            exch, code = symbol.split(':', 1)
            exch = exch.upper()
            if exch == 'ASX':
                return f"{code}.AX"
            # U.S. exchanges map directly
            return code.replace('.', '-')
        # class shares mapping like BRK.B -> BRK-B
        return symbol.replace('.', '-')
    except Exception:
        return symbol

# ----------------------------- OpenFDA utils ------------------------------- #
def fda_query(search: str, limit: int = 5) -> Optional[Dict]:
    url = "https://api.fda.gov/drug/drugsfda.json"
    params = {"search": search, "limit": str(limit)}
    backoff = 1.0
    for _ in range(5):
        try:
            r = _HTTP_SESSION.get(url, params=params, timeout=HTTP_TIMEOUT / 1000.0)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(backoff)
                backoff = min(backoff * 2.0, 30.0)
                continue
            r.raise_for_status()
            return r.json()
        except Exception:
            time.sleep(backoff)
            backoff = min(backoff * 2.0, 30.0)
    return None

def fda_recent_activity_for_company(company_name: str, days: int = 90, limit: int = 10) -> Tuple[bool, List[Dict]]:
    now = int(time.time() * 1000)
    from_date = time.strftime("%Y%m%d", time.gmtime((now - days * 86400000) / 1000))
    to_date = time.strftime("%Y%m%d", time.gmtime(now / 1000))
    # Search approvals/actions within window for this sponsor/company
    search = (
        f"(sponsor_name:\"{company_name}\"+OR+submission.company_name:\"{company_name}\")"
        f"+AND+(submission_status_date:[{from_date}+TO+{to_date}]+OR+decision_date:[{from_date}+TO+{to_date}])"
    )
    data = fda_query(search, limit=limit)
    results = (data or {}).get("results", [])
    return (len(results) > 0, results)

def _build_openfda_event(row: Dict, symbol: Optional[str] = None) -> Dict:
    source = 'openfda_approvals'
    native_id = row.get('application_number') or row.get('application', {}).get('number') or 'N/A'
    prod = (row.get('products') or [{}])[0]
    brand = prod.get('brand_name') or prod.get('brand_name_base') or 'Unknown'
    company = row.get('sponsor_name') or (row.get('sponsor') or {}).get('name') or 'Unknown'
    date_str = row.get('effective_time') or row.get('decision_date') or row.get('submission_status_date') or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    # Normalize eventTime to ISO if possible
    try:
        # if date like YYYYMMDD
        if isinstance(date_str, str) and len(date_str) == 8 and date_str.isdigit():
            event_time = f"{date_str[0:4]}-{date_str[4:6]}-{date_str[6:8]}T00:00:00Z"
        else:
            # attempt parse
            ts = int(time.mktime(time.strptime(date_str[:19], "%Y-%m-%dT%H:%M:%S"))) if 'T' in date_str else int(time.mktime(time.strptime(date_str[:10], "%Y-%m-%d")))
            event_time = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
    except Exception:
        event_time = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    title = f"FDA action: {brand} ({native_id}) by {company}"
    summary = (row.get('submission') or {}).get('submission_type', '') or ''
    url = f"https://api.fda.gov/drug/drugsfda.json?search=application_number:{native_id}"
    event_type = 'Approval/Action'
    # confidence heuristic: presence of brand and dates
    confidence = 0.8 if brand != 'Unknown' else 0.6
    # tags from keywords
    tags = [k for k in KEYWORDS_WATCH if k in (title + ' ' + summary).lower()]
    cid = _compute_event_id(source, native_id, event_time)

    return {
        "id": cid,
        "nativeId": native_id,
        "source": source,
        "symbol": symbol,
        "title": title,
        "summary": summary,
        "url": url,
        "eventType": event_type,
        "eventTime": event_time,
        "confidence": confidence,
        "tags": tags,
        "raw": row,
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

def fda_recent_approvals(days: int = 14, limit: int = 100) -> List[Dict]:
    """Fetch FDA drug approvals over the last N days using approval_date range."""
    now = int(time.time() * 1000)
    from_date_iso = time.strftime("%Y-%m-%d", time.gmtime((now - days * 86400000) / 1000))
    to_date_iso = time.strftime("%Y-%m-%d", time.gmtime(now / 1000))
    search = f"approval_date:[{from_date_iso}+TO+{to_date_iso}]"
    data = fda_query(search, limit=limit)
    return (data or {}).get("results", [])

def _build_openfda_approval_event(row: Dict) -> Dict:
    source = 'openfda_approvals'
    native_id = row.get('application_number') or row.get('application', {}).get('number') or 'N/A'
    products = row.get('products') or []
    brand = (products[0].get('brand_name') if products else None) or 'Unknown'
    sponsor = row.get('sponsor_name') or (row.get('sponsor') or {}).get('name') or 'Unknown'
    approval_date = row.get('approval_date') or row.get('effective_time') or ''
    # Normalize ISO time
    if isinstance(approval_date, str) and len(approval_date) == 10 and '-' in approval_date:
        event_time = f"{approval_date}T00:00:00Z"
    elif isinstance(approval_date, str) and len(approval_date) == 8 and approval_date.isdigit():
        event_time = f"{approval_date[0:4]}-{approval_date[4:6]}-{approval_date[6:8]}T00:00:00Z"
    else:
        event_time = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    # Active ingredients
    ingredients: List[str] = []
    if products:
        acts = products[0].get('active_ingredients') or []
        for a in acts:
            name = a.get('name')
            if name:
                ingredients.append(name)
    summary = f"Sponsor: {sponsor}; Ingredients: {', '.join(ingredients) if ingredients else 'N/A'}"
    title = f"Approval (Drug): {brand} ({native_id})"
    url = f"https://api.fda.gov/drug/drugsfda.json?search=application_number:{native_id}"
    event_type = 'Approval (Drug)'
    # Apply unified symbol resolution, tagging, confidence
    text_blob = f"{title} {summary}"
    sym, sym_conf = _resolve_symbol(text_blob)
    base_conf = 0.8
    confidence = _score_confidence(base_conf, sym_conf, text_blob)
    tags = list(dict.fromkeys(['fda', 'approval'] + _keyword_tags(text_blob)))
    cid = _compute_event_id(source, native_id, event_time)
    return {
        "id": cid,
        "nativeId": native_id,
        "source": source,
        "symbol": sym,
        "title": title,
        "summary": summary,
        "url": url,
        "eventType": event_type,
        "eventTime": event_time,
        "confidence": confidence,
        "tags": tags,
        "raw": row,
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

# ----------------------- PR RSS (generic) ---------------------------------- #
def _fetch_rss(url: str) -> List[Dict]:
	items: List[Dict] = []
	try:
		resp = _HTTP_SESSION.get(url, timeout=HTTP_TIMEOUT/1000.0)
		resp.raise_for_status()
		xml = resp.text
		root = ET.fromstring(xml)
		# Try RSS 2.0
		for it in root.findall('.//item'):
			title = (it.findtext('title') or '').strip()
			link = (it.findtext('link') or '').strip()
			pub = (it.findtext('pubDate') or '').strip()
			guid = (it.findtext('guid') or link or title)
			items.append({"title": title, "link": link, "pub": pub, "guid": guid})
		# Try Atom
		if not items:
			ns = {'a': 'http://www.w3.org/2005/Atom'}
			for entry in root.findall('a:entry', ns):
				title = (entry.findtext('a:title', default='', namespaces=ns) or '')
				link = entry.find('a:link', ns)
				url = link.get('href') if link is not None else ''
				updated = entry.findtext('a:updated', default='', namespaces=ns) or ''
				guid = (entry.findtext('a:id', default='', namespaces=ns) or url or title)
				items.append({"title": title, "link": url, "pub": updated, "guid": guid})
	except Exception:
		return items
	return items

def _build_pr_event(item: Dict) -> Dict:
	source = 'pr_rss'
	title = item.get('title') or 'Press Release'
	url = item.get('link') or ''
	pub = item.get('pub') or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
	if ',' in pub and 'GMT' not in pub and 'T' not in pub:
		# leave as-is; many RSS parsers use RFC822
		event_time = pub
	else:
		event_time = pub if 'T' in pub else (pub + 'T00:00:00Z' if len(pub) == 10 else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
	native_id = item.get('guid') or url or title
	etype = 'PR'
	# Heuristic EventType annotations
	for kw, lab in [
		('partnership', 'PR: Partnership'),
		('acquisition', 'PR: Acquisition'),
		('supply agreement', 'PR: Supply Agreement'),
		('licensing', 'PR: Licensing'),
		('definitive agreement', 'PR: Definitive Agreement'),
		('term sheet', 'PR: Term Sheet'),
		('breakthrough therapy', 'PR: Breakthrough Therapy'),
	]:
		if kw in title.lower():
			etype = lab
			break
	tags = [k for k in KEYWORDS_WATCH if k in title.lower()]
	cid = _compute_event_id(source, native_id, str(event_time))
	return {
		"id": cid,
		"nativeId": native_id,
		"source": source,
		"symbol": _symbol_from_text(title),
		"title": title,
		"summary": None,
		"url": url,
		"eventType": etype,
		"eventTime": str(event_time),
		"confidence": 0.5,
		"tags": tags,
		"raw": item,
		"createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
	}

# ----------------------- Polling Cadence (background) ---------------------- #
def _is_us_business_hours() -> bool:
	# Approx US hours 13:00–23:00 UTC Mon–Fri
	wd = time.gmtime().tm_wday  # 0=Mon
	if wd >= 5:
		return False
	H = time.gmtime().tm_hour
	return 13 <= H <= 23

def _is_au_market_hours() -> bool:
	try:
		if ZoneInfo:
			now = time.time()
			from datetime import datetime
			dt = datetime.utcfromtimestamp(now).replace(tzinfo=ZoneInfo('UTC')).astimezone(ZoneInfo('Australia/Sydney'))
			wd = dt.weekday()
			if wd >= 5:
				return False
			return 10 <= dt.hour <= 16  # 10:00–16:00 local
	except Exception:
		pass
	# Fallback rough window around 23:00–06:00 UTC
	wd = time.gmtime().tm_wday
	if wd >= 5:
		return False
	H = time.gmtime().tm_hour
	return H >= 23 or H <= 6

def _poll_openfda_approvals(interval_sec: int = 3600):
	while True:
		if _is_us_business_hours():
			try:
				for row in fda_recent_approvals(days=14, limit=100):
					ev = _build_openfda_approval_event(row)
					_upsert_catalyst_event(ev)
					time.sleep(FETCH_GAP_MS/1000.0)
			except Exception:
				pass
		time.sleep(interval_sec)

def _poll_federal_register(interval_sec: int = 1800):
	while True:
		if _is_us_business_hours():
			rows = federal_register_fda_notices(days=30, per_page=100)
			for row in rows:
				try:
					ev = _build_federal_register_event(row)
					_upsert_catalyst_event(ev)
					time.sleep(FETCH_GAP_MS/1000.0)
				except Exception:
					continue
		time.sleep(interval_sec)

def _poll_clinicaltrials_daily():
	# Run once per day at ~06:30 UTC
	while True:
		gm = time.gmtime()
		if gm.tm_hour == 6 and 25 <= gm.tm_min <= 35:
			rows = clinical_trials_readouts(days_ahead=90, page_size=100)
			for st in rows:
				try:
					ev = _build_clinical_event(st)
					_upsert_catalyst_event(ev)
					time.sleep(FETCH_GAP_MS/1000.0)
				except Exception:
					continue
			time.sleep(60)
			continue
		time.sleep(60)

def _poll_sec_atom(interval_sec: int = 420):
	# Every ~7 minutes
	while True:
		for tk in TICKERS_WATCH:
			try:
				xml = sec_company_atom(tk, 100)
				if not xml:
					continue
				for ev in _build_sec_events(xml):
					_upsert_catalyst_event(ev)
					time.sleep(FETCH_GAP_MS/1000.0)
			except Exception:
				continue
		time.sleep(interval_sec)

def _poll_pr_rss(interval_sec: int = 300):
	while True:
		for feed in PR_FEEDS:
			try:
				for item in _fetch_rss(feed):
					ev = _build_pr_event(item)
					_upsert_catalyst_event(ev)
					time.sleep(FETCH_GAP_MS/1000.0)
			except Exception:
				continue
		time.sleep(interval_sec)

def _poll_asx(interval_sec: int = 300):
	while True:
		if _is_au_market_hours():
			# Prefer official JSON endpoints if provided
			for endpoint in ASX_JSON_ENDPOINTS:
				try:
					r = _HTTP_SESSION.get(endpoint, timeout=HTTP_TIMEOUT/1000.0)
					if r.status_code in (429,500,502,503,504):
						time.sleep(1)
						continue
					r.raise_for_status()
					data = r.json()
					# Expect a list of announcements with fields: headline, url, published, code
					rows = data if isinstance(data, list) else data.get('announcements') or []
					for row in rows:
						title = str(row.get('headline') or row.get('title') or 'ASX Announcement')
						url = str(row.get('url') or '')
						pub = str(row.get('published') or row.get('date') or time.strftime("%Y-%m-%d"))
						code = str(row.get('code') or '')
						native = str(row.get('id') or url or title)
						event_time = pub if 'T' in pub else (pub + 'T00:00:00Z')
						cid = _compute_event_id('asx_announcements', native, event_time)
						ev = {
							'id': cid,
							'nativeId': native,
							'source': 'asx_announcements',
							'symbol': code or _resolve_symbol(title)[0],
							'title': title,
							'summary': None,
							'url': url,
							'eventType': 'ASX Announcement',
							'eventTime': event_time,
							'confidence': _score_confidence(0.7, bool(code), title),
							'tags': _keyword_tags(title),
							'raw': row,
							'createdAt': time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
						}
						_upsert_catalyst_event(ev)
						time.sleep(FETCH_GAP_MS/1000.0)
				except Exception:
					pass
			# Fallback RSS feeds
			for feed in ASX_FEEDS:
				try:
					for item in _fetch_rss(feed):
						ev = _build_pr_event(item)
						ev['source'] = 'asx_announcements'
						ev['eventType'] = 'ASX Announcement'
						_upsert_catalyst_event(ev)
						time.sleep(FETCH_GAP_MS/1000.0)
				except Exception:
					continue
		time.sleep(interval_sec)

_POLL_THREADS_STARTED = False
def start_background_pollers() -> None:
	global _POLL_THREADS_STARTED
	if _POLL_THREADS_STARTED:
		return
	_POLL_THREADS_STARTED = True
	# Start daemon threads; silent operation
	for target in [
		lambda: _poll_openfda_approvals(3600),
		lambda: _poll_federal_register(1800),
		_poll_clinicaltrials_daily,
		lambda: _poll_sec_atom(420),
		lambda: _poll_pr_rss(300),
		lambda: _poll_asx(300),
	]:
		th = threading.Thread(target=target, daemon=True)
		th.start()

# ----------------------- Federal Register (FDA) ----------------------------- #
def federal_register_fda_notices(days: int = 30, per_page: int = 100) -> List[Dict]:
    base = "https://www.federalregister.gov/api/v1/documents.json"
    params = {
        "conditions[agencies][]": "food-and-drug-administration",
        "conditions[type][]": "NOTICE",
        "order": "newest",
        "per_page": str(per_page),
    }
    backoff = 1.0
    for _ in range(5):
        try:
            r = _HTTP_SESSION.get(base, params=params, timeout=HTTP_TIMEOUT/1000.0)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(backoff)
                backoff = min(backoff * 2.0, 30.0)
                continue
            r.raise_for_status()
            data = r.json()
            return data.get("results", [])
        except Exception:
            time.sleep(backoff)
            backoff = min(backoff * 2.0, 30.0)
    return []

def _build_federal_register_event(row: Dict) -> Dict:
    source = 'federalregister_fda'
    native_id = row.get('document_number') or 'N/A'
    title = row.get('title') or 'FDA Notice'
    url = row.get('html_url') or row.get('pdf_url') or ''
    pub_date = row.get('publication_date') or time.strftime("%Y-%m-%d", time.gmtime())
    event_time = f"{pub_date}T00:00:00Z"
    event_type = 'FDA Notice/Meeting'
    # Heuristic tags
    heur = ['advisory committee', 'meeting', 'advisory', 'pdufa']
    base_tags = _keyword_tags(title or '')
    tags = list(dict.fromkeys(base_tags + [h for h in heur if h in (title or '').lower()]))
    sym, sym_conf = _resolve_symbol(title or '')
    base_conf = 0.85 if 'advisory' in (title or '').lower() else 0.6
    confidence = _score_confidence(base_conf, sym_conf, title or '')
    cid = _compute_event_id(source, native_id, event_time)
    return {
        "id": cid,
        "nativeId": native_id,
        "source": source,
        "symbol": sym,
        "title": title,
        "summary": None,
        "url": url,
        "eventType": event_type,
        "eventTime": event_time,
        "confidence": confidence,
        "tags": list(dict.fromkeys(tags)),
        "raw": row,
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

# ----------------------- ClinicalTrials.gov v2 ------------------------------ #
def clinical_trials_readouts(days_ahead: int = 60, page_size: int = 100) -> List[Dict]:
    base = "https://clinicaltrials.gov/api/v2/studies"
    now = int(time.time() * 1000)
    start = time.strftime("%Y-%m-%d", time.gmtime(now/1000))
    end = time.strftime("%Y-%m-%d", time.gmtime((now + days_ahead*86400000)/1000))
    params = {
        "filter.overallStatus": "Active, not recruiting,Recruiting",
        "filter.phase": "Phase 2,Phase 3",
        "filter.primaryCompletionDateStart": start,
        "filter.primaryCompletionDateEnd": end,
        "pageSize": str(page_size),
    }
    backoff = 1.0
    for _ in range(5):
        try:
            r = _HTTP_SESSION.get(base, params=params, timeout=HTTP_TIMEOUT/1000.0)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(backoff)
                backoff = min(backoff * 2.0, 30.0)
                continue
            r.raise_for_status()
            data = r.json()
            return (data.get('studies') or [])
        except Exception:
            time.sleep(backoff)
            backoff = min(backoff * 2.0, 30.0)
    return []

def _build_clinical_event(study: Dict) -> Dict:
    source = 'clinicaltrials'
    ident = ((study.get('protocolSection') or {}).get('identificationModule') or {})
    status = ((study.get('protocolSection') or {}).get('statusModule') or {})
    design = ((study.get('protocolSection') or {}).get('designModule') or {})
    title = ident.get('briefTitle') or 'Clinical Trial'
    native_id = ident.get('nctId') or title
    phase_list = (design.get('phaseList') or {}).get('phase') or []
    comp = (status.get('primaryCompletionDateStruct') or {}).get('date') or ''
    event_time = f"{comp}T00:00:00Z" if comp else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    event_type = 'Trial Milestone'
    summary = f"Overall: {status.get('overallStatus')}; Phase: {', '.join(phase_list) if phase_list else 'N/A'}; Primary Completion: {comp or 'N/A'}"
    url = f"https://clinicaltrials.gov/study/{native_id}"
    tags = _keyword_tags(title + ' ' + summary)
    sym, sym_conf = _resolve_symbol(title)
    confidence = _score_confidence(0.55, sym_conf, title + ' ' + summary)
    cid = _compute_event_id(source, native_id, event_time)
    return {
        "id": cid,
        "nativeId": native_id,
        "source": source,
        "symbol": sym,
        "title": title,
        "summary": summary,
        "url": url,
        "eventType": event_type,
        "eventTime": event_time,
        "confidence": confidence,
        "tags": tags,
        "raw": study,
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

# ----------------------- SEC Atom (company) -------------------------------- #
def sec_company_atom(cik_or_ticker: str, count: int = 100) -> Optional[str]:
    try:
        url = "https://www.sec.gov/cgi-bin/browse-edgar"
        params = {
            "action": "getcompany",
            "CIK": cik_or_ticker,
            "type": "",
            "owner": "exclude",
            "count": str(count),
            "output": "atom",
        }
        r = _HTTP_SESSION.get(url, params=params, timeout=HTTP_TIMEOUT/1000.0)
        r.raise_for_status()
        return r.text
    except Exception:
        return None

def _build_sec_events(atom_xml: str) -> List[Dict]:
    events: List[Dict] = []
    try:
        root = ET.fromstring(atom_xml)
        ns = {'a': 'http://www.w3.org/2005/Atom'}
        for entry in root.findall('a:entry', ns):
            title = (entry.findtext('a:title', default='', namespaces=ns) or '')
            link = entry.find('a:link', ns)
            url = link.get('href') if link is not None else ''
            updated = entry.findtext('a:updated', default='', namespaces=ns) or ''
            native_id = (entry.findtext('a:id', default='', namespaces=ns) or url or title)
            t = title.upper()
            # Filter for forms
            if not any(k in t for k in ['8-K', 'SC 13D', 'SC 13G', 'SC TO-T', 'S-4', '425']):
                continue
            # Map event type heuristics
            etype = 'SEC Filing'
            if '8-K' in t:
                m = re.search(r'ITEM\s+(1\.01|2\.01|1\.02|5\.02)', title, re.IGNORECASE)
                if m:
                    etype = f"8-K Item {m.group(1)}"
            elif 'SC 13D' in t:
                etype = '13D (Activist)'
            elif 'SC 13G' in t:
                etype = '13G'

            event_time = updated or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            sym, sym_conf = _resolve_symbol(title)
            base_conf = 0.7
            if etype.startswith('8-K') and '1.01' in etype:
                base_conf = 0.8
            confidence = _score_confidence(base_conf, sym_conf, title)
            cid = _compute_event_id('sec_filings', native_id, event_time)
            events.append({
                "id": cid,
                "nativeId": native_id,
                "source": 'sec_filings',
                "symbol": sym,
                "title": title,
                "summary": None,
                "url": url,
                "eventType": etype,
                "eventTime": event_time,
                "confidence": confidence,
                "tags": _keyword_tags(title),
                "raw": {"entry": title},
                "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            })
    except Exception:
        return events
    return events

# --------------------------------------------------------------------------- #
# 1. UTILITIES
# --------------------------------------------------------------------------- #
def load_config(path: str = "config.json") -> Dict:
    """Load configuration from JSON file with validation."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            config = json.load(f)
        
        # Validate required keys
        required_keys = ["user_settings"]
        if not all(key in config for key in required_keys):
            raise ValueError(f"Config missing required keys: {required_keys}")
        
        user_settings = config["user_settings"]
        required_user_keys = ["name", "preferred_industry", "risk_tolerance", "trading_style"]
        if not all(key in user_settings for key in required_user_keys):
            raise ValueError(f"User settings missing required keys: {required_user_keys}")
        
        return config
    except FileNotFoundError:
        raise FileNotFoundError(f"Config file not found: {path}")
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in config file: {e}")

def log_analysis_step(step_title: str, data: str, commentary: str = None):
    """Add a step to the analysis log."""
    log_entry = f"\n{'='*80}\n{step_title}\n{'='*80}\n\n{data}\n"
    if commentary:
        log_entry += f"\n--- ANALYST COMMENTARY ---\n{commentary}\n"
    ANALYSIS_LOG.append(log_entry)

def save_analysis_log():
    """Save the complete analysis log to a text file."""
    try:
        logs_dir = "logs"
        os.makedirs(logs_dir, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        filename = os.path.join(logs_dir, f"stock_search_analysis_log_{timestamp}.txt")
        
        # Combine all log entries
        full_log = f"STOCK SEARCH ANALYSIS LOG\n"
        full_log += f"Analysis Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        full_log += f"{'='*80}\n"
        full_log += "\n".join(ANALYSIS_LOG)
        
        with open(filename, 'w', encoding='utf-8') as f:
            f.write(full_log)
        print(f"✔ Analysis log saved to: {os.path.abspath(filename)}")
        return filename
    except Exception as e:
        print(f"Error saving analysis log: {e}")
        return None

def save_ai_report(report_content: str, stocks_data: List[Dict]) -> str:
    """Save the AI analysis report to a markdown file."""
    try:
        reports_dir = "reports"
        os.makedirs(reports_dir, exist_ok=True)
        datestamp = date.today().strftime("%Y-%m-%d")
        timestamp = datetime.now().strftime("%H-%M-%S")
        
        # Create a descriptive filename
        tickers = [stock.get('ticker', 'UNKNOWN') for stock in stocks_data[:3]]  # First 3 tickers
        ticker_str = "_".join(tickers)
        if len(stocks_data) > 3:
            ticker_str += f"_and_{len(stocks_data)-3}_more"
        
        filename = os.path.join(reports_dir, f"stock_search_analysis_{ticker_str}_{datestamp}_{timestamp}.md")
        
        # Add header information
        report_header = f"""# Stock Search Analysis Report

**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
**Stocks Analyzed:** {len(stocks_data)}
**Analysis Type:** Stock Search and Screening

## Analyzed Stocks
"""
        
        # Add stock list
        for i, stock in enumerate(stocks_data, 1):
            ticker = stock.get('ticker', 'UNKNOWN')
            company_name = stock.get('company_name', 'N/A')
            report_header += f"{i}. **{ticker}** - {company_name}\n"
        
        report_header += "\n---\n\n"
        
        # Combine header and content
        full_report = report_header + report_content
        
        with open(filename, 'w', encoding='utf-8') as f:
            f.write(full_report)
        print(f"✔ AI report saved to: {os.path.abspath(filename)}")
        return filename
    except Exception as e:
        print(f"Error saving AI report: {e}")
        return None

def rules_from_prefs(prefs: Dict) -> Dict:
    """Map questionnaire answers → FMP screener parameters.

    Convert user-friendly categories to FMP sector names to avoid empty results.
    """
    # Map UI terms -> FMP canonical sectors
    sector_map = {
        "Technology": "Technology",
        "Mining & Resources": "Basic Materials",
        "Healthcare & Biotech": "Healthcare",
        "Financials & Banking": "Financial Services",
        "Renewable Energy": "Energy",
        "Consumer Goods & Retail": "Consumer Cyclical",
        "Real Estate & Infrastructure": "Real Estate",
        "No preference": None,
    }

    user_sector_choice = prefs.get("preferred_industry", "No preference")
    sector = sector_map.get(user_sector_choice, None)

    risk_map = {
        "Low": {"betaLowerThan": 0.9, "marketCapMoreThan": 5_000_000_000},
        "Medium": {"betaLowerThan": 1.3, "marketCapMoreThan": 1_000_000_000},
        "High": {"marketCapMoreThan": 100_000_000},  # Broader: just require >$100M market cap
    }

    # Note: epsgrowthMoreThan parameter doesn't exist in FMP API
    # Using revenueGrowthMoreThan instead for growth investing
    style_filters = {
        "Dividend investing": {"dividendMoreThan": 0.025},
        "Growth investing": {},  # Removed epsgrowthMoreThan as it's not a valid parameter
        "Value investing": {"peLowerThan": 15},
    }

    return {
        **({"sector": sector} if sector else {}),
        **risk_map.get(prefs["risk_tolerance"], {}),
        **style_filters.get(prefs["trading_style"], {}),
    }

def fmp_screen(filters: Dict, limit: int = 100) -> Optional[List[Dict]]:
    """Hit Financial Modeling Prep stock-screener endpoint with proper error handling."""
    url = "https://financialmodelingprep.com/api/v3/stock-screener"
    payload = {**filters, "limit": limit, "apikey": FMP_KEY}
    
    try:
        resp = requests.get(url, params=payload, timeout=30)
        resp.raise_for_status()
        
        data = resp.json()
        
        # Validate response
        if not data:
            print("FMP API returned empty response")
            return None
        
        if not isinstance(data, list):
            print(f"FMP API returned unexpected data type: {type(data)}")
            return None
        
        time.sleep(FMP_RATE_LIMIT)  # Rate limiting
        return data
        
    except requests.exceptions.Timeout:
        print("FMP API request timed out")
        return None
    except requests.exceptions.HTTPError as e:
        print(f"FMP API HTTP error: {e}")
        return None
    except requests.exceptions.RequestException as e:
        print(f"FMP API request failed: {e}")
        return None
    except json.JSONDecodeError as e:
        print(f"FMP API returned invalid JSON: {e}")
        return None
    except Exception as e:
        print(f"Unexpected error calling FMP API: {e}")
        return None

def safe_get_numeric(value, default: float = 0.0) -> float:
    """Safely convert value to float, handling None and invalid types."""
    if value is None:
        return default
    try:
        return float(value)
    except (ValueError, TypeError):
        return default

def enrich(ticker: str) -> Optional[Dict]:
    """Add price / fundamentals and news sentiment with comprehensive error handling."""
    if ticker in CACHE:
        return CACHE[ticker]

    # yfinance data retrieval
    try:
        yftk = yf.Ticker(ticker)
        info = yftk.fast_info

        # Handle potential None values with safe defaults
        beta = safe_get_numeric(info.get("beta"), 1.0)
        pe = safe_get_numeric(info.get("trailingPE"))
        div = safe_get_numeric(info.get("dividendYield"))
        cap = safe_get_numeric(info.get("marketCap"))
        price = safe_get_numeric(info.get("lastPrice"))
        
        # Validate that we got meaningful data
        if price == 0:
            print(f"WARNING: {ticker}: No valid price data available")
            return None
            
        time.sleep(YFINANCE_RATE_LIMIT)  # Rate limiting
        
    except Exception as e:
        print(f"WARNING: {ticker}: yfinance error ({str(e)[:100]}...)")
        return None

    # Skip Finnhub sentiment data (requires paid subscription)
    buzz, score = 0, 0

    row = {
        "ticker": ticker,
        "price": price,
        "beta": beta,
        "pe": pe if pe > 0 else None,  # Handle negative PE ratios
        "div_yield": div,
        "mcap": cap,
        "buzz": buzz,
        "news_score": score,
    }
    
    CACHE[ticker] = row
    return row

def score_row(row: Dict, prefs: Dict) -> float:
    """Improved scoring model with better error handling."""
    s = 0.0
    
    # Note: News sentiment scoring removed (requires paid Finnhub subscription)
    
    # Beta penalty (prefer stocks close to market beta of 1.0)
    beta = safe_get_numeric(row.get("beta"), 1.0)
    s -= 8 * abs(beta - 1)
    
    # Dividend yield bonus
    div_yield = safe_get_numeric(row.get("div_yield"), 0)
    s += 25 * div_yield * 100  # Convert to percentage
    
    # Trading style bonuses
    if prefs["trading_style"] == "Growth investing":
        # Since we can't filter by EPS growth in FMP screener,
        # give bonus for high market cap (growth companies tend to be larger)
        mcap = safe_get_numeric(row.get("mcap"), 0)
        if mcap > 10_000_000_000:  # $10B+ market cap
            s += 10
    
    # Value investing bonus for low PE
    pe = row.get("pe")
    if pe is not None and pe > 0 and pe < 15:
        s += 5
    
    # Note: News coverage bonus removed (requires paid Finnhub subscription)
    
    return s

def get_comprehensive_data(ticker: str) -> Optional[Dict]:
    """Get comprehensive financial data for a stock using yfinance."""
    try:
        stock = yf.Ticker(ticker)
        
        # Get various data
        info = stock.info
        financials = stock.financials
        balance_sheet = stock.balance_sheet
        cash_flow = stock.cashflow
        
        # Get historical data for technical analysis
        hist = stock.history(period="1y")
        if hist.empty:
            print(f"WARNING: {ticker}: No historical data available")
            return None
        
        # Calculate technical indicators
        current_price = hist['Close'].iloc[-1] if not hist.empty else 0
        year_high = hist['High'].max() if not hist.empty else 0
        year_low = hist['Low'].min() if not hist.empty else 0
        
        # Calculate price performance
        if len(hist) >= 252:  # At least 1 year of data
            year_return = ((current_price - hist['Close'].iloc[-252]) / hist['Close'].iloc[-252]) * 100
        else:
            year_return = 0
            
        if len(hist) >= 90:  # At least 3 months
            quarter_return = ((current_price - hist['Close'].iloc[-90]) / hist['Close'].iloc[-90]) * 100
        else:
            quarter_return = 0
        
        # Calculate volatility (annualized)
        daily_returns = hist['Close'].pct_change().dropna()
        volatility = daily_returns.std() * (252 ** 0.5) * 100 if not daily_returns.empty else 0
        
        # Extract key financial metrics
        data = {
            "ticker": ticker,
            "company_name": info.get("longName", "N/A"),
            "sector": info.get("sector", "N/A"),
            "industry": info.get("industry", "N/A"),
            "current_price": round(current_price, 2),
            "market_cap": info.get("marketCap", 0),
            "enterprise_value": info.get("enterpriseValue", 0),
            "pe_ratio": info.get("trailingPE", 0),
            "forward_pe": info.get("forwardPE", 0),
            "peg_ratio": info.get("pegRatio", 0),
            "price_to_book": info.get("priceToBook", 0),
            "price_to_sales": info.get("priceToSalesTrailing12Months", 0),
            "dividend_yield": info.get("dividendYield", 0),
            "dividend_rate": info.get("dividendRate", 0),
            "payout_ratio": info.get("payoutRatio", 0),
            "beta": info.get("beta", 1.0),
            "year_high": round(year_high, 2),
            "year_low": round(year_low, 2),
            "year_return": round(year_return, 2),
            "quarter_return": round(quarter_return, 2),
            "volatility": round(volatility, 2),
            "revenue": info.get("totalRevenue", 0),
            "revenue_growth": info.get("revenueGrowth", 0),
            "earnings_growth": info.get("earningsGrowth", 0),
            "profit_margin": info.get("profitMargins", 0),
            "operating_margin": info.get("operatingMargins", 0),
            "return_on_equity": info.get("returnOnEquity", 0),
            "return_on_assets": info.get("returnOnAssets", 0),
            "debt_to_equity": info.get("debtToEquity", 0),
            "current_ratio": info.get("currentRatio", 0),
            "quick_ratio": info.get("quickRatio", 0),
            "free_cash_flow": info.get("freeCashflow", 0),
            "operating_cash_flow": info.get("operatingCashflow", 0),
            "recommendation": info.get("recommendationMean", 0),
            "target_price": info.get("targetMeanPrice", 0),
            "analyst_count": info.get("numberOfAnalystOpinions", 0),
        }
        
        time.sleep(YFINANCE_RATE_LIMIT)
        return data
        
    except Exception as e:
        print(f"WARNING: {ticker}: Error getting comprehensive data ({str(e)[:100]}...)")
        return None

def analyze_with_openai(stocks_data: List[Dict]) -> None:
    """Send stock data to OpenAI for analysis and comparison with streaming output."""
    if not OPENAI_CLIENT:
        print("OpenAI client not available. Skipping AI analysis.")
        return
    
    try:
        # Prepare data for analysis
        analysis_prompt = f"""
As a financial analyst, please analyze and compare these {len(stocks_data)} stocks from my investment shortlist. 
Provide a comprehensive assessment including:

1. Overall market positioning and sector analysis
2. Financial health and valuation comparison  
3. Growth prospects and risk assessment
4. Investment recommendations with reasoning
5. Ranking of the stocks from most to least attractive

Stock Data:
{json.dumps(stocks_data, indent=2)}

Please provide detailed insights, highlight any red flags, and give specific recommendations for each stock.
"""

        print("\n🤖 AI Analysis:")
        print("-" * 40)
        
        # Stream the response and capture content
        stream = OPENAI_CLIENT.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are an expert financial analyst with deep knowledge of equity markets, fundamental analysis, and investment strategy."},
                {"role": "user", "content": analysis_prompt}
            ],
            max_completion_tokens=8000,
            stream=True
        )
        
        # Capture the full response content
        full_response = ""
        
        # Print each chunk as it arrives and capture it
        for chunk in stream:
            if chunk.choices[0].delta.content is not None:
                content = chunk.choices[0].delta.content
                full_response += content
                print(content, end='', flush=True)
        
        print("\n")  # Add newline after streaming completes
        
        # Save the AI report
        if full_response.strip():
            report_filename = save_ai_report(full_response, stocks_data)
            if report_filename:
                print(f"📄 AI analysis report saved to: {report_filename}")
            
            # Log the AI analysis step
            log_analysis_step("AI ANALYSIS", full_response, "AI-generated analysis of stock shortlist")
        
    except Exception as e:
        error_msg = f"ERROR: OpenAI analysis failed: {e}"
        print(error_msg)
        log_analysis_step("AI ANALYSIS ERROR", error_msg)
        return

def enhance_shortlist(csv_file: str = "stockboy_shortlist.csv") -> Optional[pd.DataFrame]:
    """Enhance the existing shortlist with comprehensive financial data."""
    try:
        # Read existing shortlist
        df = pd.read_csv(csv_file)
        print(f"\nEnhancing {len(df)} stocks with comprehensive financial data...")
        log_analysis_step("ENHANCEMENT START", f"Starting enhancement of {len(df)} stocks from {csv_file}")
        
        enhanced_data = []
        
        for i, row in df.iterrows():
            ticker = row['ticker']
            print(f"Getting comprehensive data for {ticker} ({i+1}/{len(df)})...")
            
            comp_data = get_comprehensive_data(ticker)
            if comp_data:
                enhanced_data.append(comp_data)
            else:
                log_analysis_step("ENHANCEMENT WARNING", f"Failed to get comprehensive data for {ticker}", "Data retrieval failed for this ticker")
        
        if not enhanced_data:
            error_msg = "ERROR: No enhanced data could be retrieved"
            print(error_msg)
            log_analysis_step("ENHANCEMENT ERROR", error_msg)
            return None
        
        # Create enhanced DataFrame
        enhanced_df = pd.DataFrame(enhanced_data)
        
        # Save enhanced data to CSV
        enhanced_file = "stockboy_shortlist_enhanced.csv"
        enhanced_df.to_csv(enhanced_file, index=False)
        print(f"\nEnhanced data saved to {enhanced_file}")
        
        log_analysis_step("ENHANCEMENT COMPLETE", f"Enhanced data saved to {enhanced_file} with {len(enhanced_df)} stocks", "Comprehensive financial data collection completed")
        
        return enhanced_df
        
    except Exception as e:
        error_msg = f"ERROR: Failed to enhance shortlist: {e}"
        print(error_msg)
        log_analysis_step("ENHANCEMENT ERROR", error_msg)
        return None

def display_enhanced_data(df: pd.DataFrame) -> None:
    """Display enhanced financial data in a clean, readable format."""
    print("\n" + "="*80)
    print("ENHANCED FINANCIAL ANALYSIS")
    print("="*80)
    
    for _, row in df.iterrows():
        print(f"\n📊 {row['ticker']} - {row['company_name']}")
        print(f"    Sector: {row['sector']} | Industry: {row['industry']}")
        print(f"    Current Price: ${row['current_price']:,.2f}")
        
        # Valuation metrics
        print(f"\n💰 Valuation:")
        print(f"    Market Cap: ${row['market_cap']:,.0f}")
        print(f"    P/E Ratio: {row['pe_ratio']:.2f}" if row['pe_ratio'] > 0 else "    P/E Ratio: N/A")
        print(f"    Forward P/E: {row['forward_pe']:.2f}" if row['forward_pe'] > 0 else "    Forward P/E: N/A")
        print(f"    PEG Ratio: {row['peg_ratio']:.2f}" if row['peg_ratio'] > 0 else "    PEG Ratio: N/A")
        print(f"    Price/Book: {row['price_to_book']:.2f}" if row['price_to_book'] > 0 else "    Price/Book: N/A")
        print(f"    Price/Sales: {row['price_to_sales']:.2f}" if row['price_to_sales'] > 0 else "    Price/Sales: N/A")
        
        # Performance metrics
        print(f"\n📈 Performance:")
        print(f"    1-Year Return: {row['year_return']:.2f}%")
        print(f"    3-Month Return: {row['quarter_return']:.2f}%")
        print(f"    Volatility: {row['volatility']:.2f}%")
        print(f"    Beta: {row['beta']:.2f}")
        print(f"    52-Week Range: ${row['year_low']:.2f} - ${row['year_high']:.2f}")
        
        # Financial health
        print(f"\n💼 Financial Health:")
        print(f"    Profit Margin: {row['profit_margin']*100:.2f}%" if row['profit_margin'] > 0 else "    Profit Margin: N/A")
        print(f"    ROE: {row['return_on_equity']*100:.2f}%" if row['return_on_equity'] > 0 else "    ROE: N/A")
        print(f"    ROA: {row['return_on_assets']*100:.2f}%" if row['return_on_assets'] > 0 else "    ROA: N/A")
        print(f"    Debt/Equity: {row['debt_to_equity']:.2f}" if row['debt_to_equity'] > 0 else "    Debt/Equity: N/A")
        print(f"    Current Ratio: {row['current_ratio']:.2f}" if row['current_ratio'] > 0 else "    Current Ratio: N/A")
        
        # Dividends
        if row['dividend_yield'] > 0:
            print(f"\n💰 Dividend:")
            print(f"    Yield: {row['dividend_yield']*100:.2f}%")
            print(f"    Annual Rate: ${row['dividend_rate']:.2f}")
            print(f"    Payout Ratio: {row['payout_ratio']*100:.2f}%" if row['payout_ratio'] > 0 else "    Payout Ratio: N/A")
        
        # Analyst data
        if row['analyst_count'] > 0:
            print(f"\n👥 Analyst Coverage:")
            print(f"    Number of Analysts: {row['analyst_count']}")
            print(f"    Recommendation Score: {row['recommendation']:.2f}" if row['recommendation'] > 0 else "    Recommendation Score: N/A")
            print(f"    Target Price: ${row['target_price']:.2f}" if row['target_price'] > 0 else "    Target Price: N/A")
        
        print("-" * 60)

# --------------------------------------------------------------------------- #
# 2.  MAIN DRIVER
# --------------------------------------------------------------------------- #
def main() -> None:
    try:
        # Start logging the analysis
        start_time = datetime.now()
        log_analysis_step("ANALYSIS START", f"Stock search analysis started at {start_time.strftime('%Y-%m-%d %H:%M:%S')}")
        
        config = load_config()
        prefs = config["user_settings"]
        
        # Log configuration
        log_analysis_step("CONFIGURATION", json.dumps(config, indent=2), "User preferences and configuration loaded")
        
        output_file = "stockboy_shortlist.csv"
        enhanced_file = "stockboy_shortlist_enhanced.csv"
        
        # Store initial file existence states
        basic_existed = os.path.exists(output_file)
        enhanced_existed = os.path.exists(enhanced_file)
        
        # Check if basic shortlist already exists
        if basic_existed:
            print(f"📁 Found existing shortlist: {output_file}")
            print("⏭️  Skipping initial screening and loading existing data...")
            df = pd.read_csv(output_file)
            log_analysis_step("EXISTING DATA LOADED", f"Loaded existing shortlist from {output_file} with {len(df)} stocks")
        else:
            print(f"Hello {prefs['name']} - running screener for '{prefs['preferred_industry']}' stocks...")

            rules = rules_from_prefs(prefs)
            print(f"Screening criteria: {rules}")
            log_analysis_step("SCREENING CRITERIA", json.dumps(rules, indent=2), "Screening rules generated from user preferences")
            
            raw = fmp_screen(rules, limit=150)
            
            if not raw:
                error_msg = "No matches found or API error occurred. Try loosening your filters."
                print(error_msg)
                log_analysis_step("SCREENING ERROR", error_msg)
                return

            print(f"FMP screener returned {len(raw)} stocks")
            log_analysis_step("INITIAL SCREENING", f"FMP screener returned {len(raw)} stocks", "Initial screening completed")

            # Process enrichment with progress tracking
            enriched = []
            total_stocks = len(raw)
            
            # Define problematic tickers to skip
            problematic_tickers = {
                "WDCVV", "AZPN", "VIAC", "ATH", "MRO", "COG", "RE", "ABMD", "CEA"
            }
            
            for i, item in enumerate(raw, 1):
                if "symbol" not in item:
                    print(f"WARNING: Stock entry missing symbol field: {item}")
                    continue
                    
                symbol = item["symbol"]
                
                # Skip problematic tickers that fail yfinance downloads
                if symbol in problematic_tickers:
                    print(f"Skipping problematic ticker {symbol} ({i}/{total_stocks})...")
                    continue
                
                print(f"Processing {symbol} ({i}/{total_stocks})...")
                
                enriched_data = enrich(symbol)
                if enriched_data is not None:
                    enriched.append(enriched_data)
            
            if not enriched:
                error_msg = "ERROR: No valid stocks remained after enrichment. All stocks had data issues."
                print(error_msg)
                log_analysis_step("ENRICHMENT ERROR", error_msg)
                return
            
            print(f"Successfully enriched {len(enriched)} stocks")
            log_analysis_step("ENRICHMENT COMPLETE", f"Successfully enriched {len(enriched)} stocks", "Stock data enrichment completed")
            
            # Calculate scores
            for r in enriched:
                r["score"] = score_row(r, prefs)

            # Sort and select top performers
            ranked = sorted(enriched, key=lambda x: x["score"], reverse=True)[:10]
            
            if not ranked:
                error_msg = "ERROR: No stocks to rank"
                print(error_msg)
                log_analysis_step("RANKING ERROR", error_msg)
                return
            
            # Create DataFrame and save results
            df = pd.DataFrame(ranked)
            df.to_csv(output_file, index=False)

                    # Pretty terminal output
        pd.set_option("display.max_columns", None)
        pd.set_option("display.width", None)
        pd.set_option("display.max_colwidth", 20)
        
        print("\nTop matches:")
        display_df = df[["ticker", "price", "score", "pe", "div_yield"]]
        
        # Format numeric columns for better display
        display_df = display_df.copy()
        display_df["price"] = display_df["price"].round(2)
        display_df["score"] = display_df["score"].round(2)
        display_df["pe"] = display_df["pe"].round(2) if display_df["pe"].notna().any() else display_df["pe"]
        display_df["div_yield"] = (display_df["div_yield"] * 100).round(2)  # Convert to percentage
        
        print(display_df.to_string(index=False))
        print(f"\nSaved to {output_file}")
        
        # Log the ranked results
        log_analysis_step("RANKING COMPLETE", display_df.to_string(), "Top 10 stocks ranked by score")
        
        # Offer deep research option
        print("\n" + "="*80)
        print("DEEP RESEARCH OPTION")
        print("="*80)
        print("Would you like to perform deep research on any of these stocks?")
        print("This will provide comprehensive financial analysis and AI insights.")
        
        try:
            research_choice = input("\nEnter ticker symbol for deep research (or press ENTER to skip): ").strip().upper()
            if research_choice and research_choice in df['ticker'].values:
                print(f"\nLaunching deep research for {research_choice}...")
                try:
                    from deep_research import DeepResearchTool
                    research_tool = DeepResearchTool()
                    research_tool.run(research_choice)
                except Exception as e:
                    print(f"Error launching deep research: {e}")
            elif research_choice:
                print(f"Ticker {research_choice} not found in the results. Please enter a valid ticker from the list above.")
        except Exception:
            pass
        
        # Check if enhanced data already exists
        if enhanced_existed:
            print(f"📁 Found existing enhanced data: {enhanced_file}")
            print("⏭️  Skipping enhancement phase and loading existing enhanced data...")
            enhanced_df = pd.read_csv(enhanced_file)
            log_analysis_step("ENHANCED DATA LOADED", f"Loaded existing enhanced data from {enhanced_file} with {len(enhanced_df)} stocks")
        else:
            # Enhanced analysis section
            print("\n" + "="*80)
            print("STARTING ENHANCED ANALYSIS")
            print("="*80)
            
            # Get comprehensive financial data
            enhanced_df = enhance_shortlist(output_file)
            if enhanced_df is not None:
                log_analysis_step("ENHANCED ANALYSIS COMPLETE", f"Enhanced analysis completed for {len(enhanced_df)} stocks", "Comprehensive financial data collected")
        
        # Proceed with analysis if we have enhanced data
        if enhanced_df is not None and not enhanced_df.empty:
            # Display enhanced data only if it was just created (not loaded from existing file)
            if not enhanced_existed:
                display_enhanced_data(enhanced_df)
                log_analysis_step("ENHANCED DATA DISPLAY", "Enhanced financial data displayed", "Comprehensive financial metrics shown")
            else:
                print(f"📊 Loaded {len(enhanced_df)} stocks from existing enhanced data")
            
            # Offer deep research option after enhanced data display
            print("\n" + "="*80)
            print("DEEP RESEARCH OPTION")
            print("="*80)
            print("Would you like to perform deep research on any of these stocks?")
            print("This will provide comprehensive financial analysis and AI insights.")
            
            try:
                research_choice = input("\nEnter ticker symbol for deep research (or press ENTER to skip): ").strip().upper()
                if research_choice and research_choice in enhanced_df['ticker'].values:
                    print(f"\nLaunching deep research for {research_choice}...")
                    try:
                        from deep_research import DeepResearchTool
                        research_tool = DeepResearchTool()
                        research_tool.run(research_choice)
                    except Exception as e:
                        print(f"Error launching deep research: {e}")
                elif research_choice:
                    print(f"Ticker {research_choice} not found in the results. Please enter a valid ticker from the list above.")
            except Exception:
                pass
                
            # Get AI analysis
            print("\n" + "="*80)
            print("AI ANALYSIS & RECOMMENDATIONS")
            print("="*80)
            
            stocks_data = enhanced_df.to_dict('records')
            analyze_with_openai(stocks_data)
                
            # Summary
            print("\n" + "="*80)
            print("ANALYSIS COMPLETE")
            print("="*80)
            
            if enhanced_existed:
                print(f"✅ Enhanced data file: {enhanced_file}")
            else:
                print(f"✅ Enhanced data saved to: {enhanced_file}")
                
            if basic_existed:
                print(f"✅ Basic shortlist file: {output_file}")
            else:
                print(f"✅ Basic shortlist saved to: {output_file}")
                
            print(f"✅ Analyzed {len(enhanced_df)} stocks")
            
            # Log completion
            end_time = datetime.now()
            duration = end_time - start_time
            log_analysis_step("ANALYSIS COMPLETE", f"Analysis completed successfully in {duration.total_seconds():.2f} seconds", "Stock search analysis finished")
            
        else:
            error_msg = "❌ Enhanced analysis failed or no data available. Using basic shortlist only."
            print(error_msg)
            log_analysis_step("ENHANCED ANALYSIS ERROR", error_msg)
        
        # Save the complete analysis log
        log_filename = save_analysis_log()
        if log_filename:
            print(f"📋 Complete analysis log saved to: {log_filename}")
        
    except Exception as e:
        error_msg = f"ERROR: Application failed: {e}"
        print(error_msg)
        log_analysis_step("FATAL ERROR", error_msg)
        import traceback
        traceback.print_exc()
        
        # Save the analysis log even if there was an error
        log_filename = save_analysis_log()
        if log_filename:
            print(f"📋 Error log saved to: {log_filename}")
    finally:
        try:
            input("\nPress ENTER to return to the main menu...")
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# 2a.  AGGRESSIVE MODE DRIVER
# --------------------------------------------------------------------------- #
def run_aggressive_stock_search() -> None:
    """Aggressive search focusing on short-term catalysts and momentum."""
    try:
        start_time = datetime.now()
        log_analysis_step("AGG_START", f"Aggressive search started at {start_time:%Y-%m-%d %H:%M:%S}")

        # Load user prefs for name only; ignore style constraints in aggressive mode
        config = load_config()
        user_name = config.get("user_settings", {}).get("name", "USER")
        print(f"Hello {user_name} - running aggressive screener for short-term catalysts...")

        # Baseline universe: small/mid caps, U.S. exchanges, exclude funds/ETFs
        base_filters = {
            "marketCapMoreThan": 150_000_000,  # >= $150M
            "marketCapLowerThan": 20_000_000_000,  # <= $20B
            "exchange": "nyse,nasdaq,amex",
            "isEtf": "false",
        }

        raw = fmp_screen(base_filters, limit=200)
        if not raw:
            error_msg = "No base universe from FMP; try again later."
            print(error_msg)
            log_analysis_step("AGG_ERROR", error_msg)
            return

        # Heuristic catalyst filters using batched yfinance history (no slow per-ticker .info calls)
        lookback_days = 90

        # Pre-filter symbols to avoid obvious non-stocks (mutual funds typically end with X)
        # Also exclude known problematic tickers that fail yfinance downloads
        def _skip_symbol(sym: str) -> bool:
            s = (sym or "").upper().strip()
            if not s:
                return True
            if s.endswith("X"):
                return True
            if s.startswith("^") or s.startswith("$"):
                return True
            
            # Exclude known problematic tickers that fail yfinance downloads
            problematic_tickers = {
                "WDCVV", "AZPN", "VIAC", "ATH", "MRO", "COG", "RE", "ABMD", "CEA"
            }
            if s in problematic_tickers:
                return True
                
            return False

        symbols_all = [it.get("symbol") for it in raw if it.get("symbol")]
        symbols_all = [s for s in symbols_all if not _skip_symbol(s)]
        if not symbols_all:
            print("No viable symbols from screener after filters.")
            log_analysis_step("AGG_EMPTY", "No viable symbols from screener after filters.")
            return

        # Map to Yahoo symbols
        yahoo_map = {s: (_yf_symbol(s) or s) for s in symbols_all}
        yahoo_syms = list({v for v in yahoo_map.values() if v})

        # Batch download 6 months history for all candidates
        try:
            hist = yf.download(
                tickers=" ".join(yahoo_syms),
                period="6mo",
                auto_adjust=False,
                progress=False,
                group_by='ticker',
                threads=True,
            )
        except Exception as e:
            print(f"ERROR: yfinance batch download failed: {e}")
            log_analysis_step("AGG_ERROR", f"yfinance batch download failed: {e}")
            return

        # Compute momentum and volume spike per symbol
        momentum_gate: Dict[str, Dict[str, float]] = {}
        for sym, yfs in yahoo_map.items():
            try:
                df = hist
                # Handle single vs multi-ticker DataFrame layouts
                if isinstance(hist.columns, pd.MultiIndex):
                    if yfs not in hist.columns.get_level_values(0):
                        continue
                    df = hist[yfs]
                # df now has columns like ['Open','High','Low','Close','Adj Close','Volume']
                if df is None or df.empty or len(df) < 60:
                    continue
                recent = df.iloc[-60:]
                close0 = float(recent["Close"].iloc[0])
                close1 = float(recent["Close"].iloc[-1])
                if close0 == 0:
                    continue
                ret_3m = (close1 - close0) / close0
                vol_spike = False
                try:
                    vol_spike = float(recent["Volume"].iloc[-5:].mean()) > 1.5 * float(recent["Volume"].mean())
                except Exception:
                    vol_spike = False
                momentum_gate[sym] = {
                    "ret_3m": round(ret_3m * 100, 2),
                    "vol_spike": bool(vol_spike),
                    "last_price": round(close1, 4),
                }
            except Exception:
                continue

        if not momentum_gate:
            msg = "No symbols passed momentum/volume gating."
            print(msg)
            log_analysis_step("AGG_EMPTY", msg)
            return

        # Enrich only symbols that passed at least one gate
        gated_syms = [s for s, m in momentum_gate.items() if (m.get("ret_3m", 0) > 10) or m.get("vol_spike")]
        if not gated_syms:
            msg = "No symbols passed the gating thresholds."
            print(msg)
            log_analysis_step("AGG_EMPTY", msg)
            return

        candidates: List[Dict] = []
        for sym in gated_syms:
            base = momentum_gate[sym]
            data = enrich(sym) or {"ticker": sym, "beta": None, "div_yield": None, "price": base.get("last_price")}
            high_beta = (data.get("beta") or 1.0) > 1.2
            # No slow targetMeanPrice or FDA calls in the loop
            if base["ret_3m"] > 10 or base["vol_spike"] or high_beta:
                cand = {**data}
                cand.update({
                    "ret_3m": base["ret_3m"],
                    "vol_spike": base["vol_spike"],
                    "target_upside_pct": 0.0,
                    "fda_recent": False,
                })
                candidates.append(cand)

        if not candidates:
            msg = "No aggressive candidates matched momentum/catalyst heuristics."
            print(msg)
            log_analysis_step("AGG_EMPTY", msg)
            return

        # Prioritize by combo score: momentum, target upside, dividend penalty (prefer non-dividend for momentum), beta
        def agg_score(r: Dict) -> float:
            score = 0.0
            score += (r.get("ret_3m", 0)) * 0.6
            score += (r.get("target_upside_pct", 0)) * 0.5
            score += (1 if r.get("vol_spike") else 0) * 5
            # mild preference for higher beta in aggressive mode
            score += max(0.0, (r.get("beta") or 1.0) - 1.0) * 5
            # slight penalty for high dividend yield (less momentum-y)
            score -= (r.get("div_yield") or 0) * 100 * 0.5
            # FDA boost
            score += 8 if r.get("fda_recent") else 0
            return score

        ranked = sorted(candidates, key=agg_score, reverse=True)[:15]

        df = pd.DataFrame(ranked)
        df.to_csv("stockboy_shortlist_aggressive.csv", index=False)

        pd.set_option("display.max_columns", None)
        pd.set_option("display.width", None)
        pd.set_option("display.max_colwidth", 20)

        print("\nAggressive candidates (top 15):")
        cols = [c for c in ["ticker", "price", "ret_3m", "target_upside_pct", "beta", "div_yield"] if c in df.columns]
        print(df[cols].round(2).to_string(index=False))

        log_analysis_step("AGG_RESULTS", df[cols].round(2).to_string(index=False), "Aggressive momentum/catalyst ranking")
        
        # Offer deep research option for aggressive search
        print("\n" + "="*80)
        print("DEEP RESEARCH OPTION")
        print("="*80)
        print("Would you like to perform deep research on any of these aggressive candidates?")
        print("This will provide comprehensive financial analysis and AI insights.")
        
        try:
            research_choice = input("\nEnter ticker symbol for deep research (or press ENTER to skip): ").strip().upper()
            if research_choice and research_choice in df['ticker'].values:
                print(f"\nLaunching deep research for {research_choice}...")
                try:
                    from deep_research import DeepResearchTool
                    research_tool = DeepResearchTool()
                    research_tool.run(research_choice)
                except Exception as e:
                    print(f"Error launching deep research: {e}")
            elif research_choice:
                print(f"Ticker {research_choice} not found in the results. Please enter a valid ticker from the list above.")
        except Exception:
            pass

        # Enhanced details (reuse existing comprehensive fetch)
        print("\n" + "="*80)
        print("AGGRESSIVE ENHANCED SNAPSHOT (brief)")
        print("="*80)
        snap = []
        for r in ranked[:8]:
            comp = get_comprehensive_data(r["ticker"]) or {}
            snap.append({
                "ticker": r["ticker"],
                "company_name": comp.get("company_name", "N/A"),
                "current_price": comp.get("current_price"),
                "year_return": comp.get("year_return"),
                "volatility": comp.get("volatility"),
                "analyst_count": comp.get("analyst_count"),
                "target_price": comp.get("target_price"),
            })

        if snap:
            snap_df = pd.DataFrame(snap)
            print(snap_df.to_string(index=False))
            
            # Offer deep research option for enhanced snapshot
            print("\n" + "="*80)
            print("DEEP RESEARCH OPTION")
            print("="*80)
            print("Would you like to perform deep research on any of these stocks?")
            print("This will provide comprehensive financial analysis and AI insights.")
            
            try:
                research_choice = input("\nEnter ticker symbol for deep research (or press ENTER to skip): ").strip().upper()
                if research_choice and research_choice in snap_df['ticker'].values:
                    print(f"\nLaunching deep research for {research_choice}...")
                    try:
                        from deep_research import DeepResearchTool
                        research_tool = DeepResearchTool()
                        research_tool.run(research_choice)
                    except Exception as e:
                        print(f"Error launching deep research: {e}")
                elif research_choice:
                    print(f"Ticker {research_choice} not found in the results. Please enter a valid ticker from the list above.")
            except Exception:
                pass

        # Optional AI commentary
        if OPENAI_CLIENT and ranked:
            try:
                msg = (
                    "Find publicly traded stocks with high short-term growth potential and higher risk tolerance. "
                    "Prioritize companies with recent or upcoming catalysts such as FDA approvals, major partnerships, "
                    "insider buying patterns, or merger/acquisition activity. Focus on opportunities that could see "
                    "significant price movement in the next 1–3 months. Limit results to stocks with sufficient trading "
                    "volume and verifiable news catalysts."
                )
                print("\n" + "="*80)
                print("AI COMMENTARY (Aggressive Mode)")
                print("="*80)
                OPENAI_CLIENT.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[
                        {"role": "system", "content": "You are an expert momentum and catalyst trader."},
                        {"role": "user", "content": msg + "\n\nShortlist:\n" + json.dumps(ranked[:8], indent=2)}
                    ],
                    max_completion_tokens=1200,
                    stream=True,
                )
            except Exception as e:
                print(f"AI commentary error: {e}")

        # Save log
        log_filename = save_analysis_log()
        if log_filename:
            print(f"📋 Complete analysis log saved to: {log_filename}")

        # Normalize and store FDA catalyst events for ranked tickers
        try:
            for r in ranked:
                if r.get("fda_recent"):
                    # attempt to fetch a small set and store
                    company_symbol = r.get("ticker")
                    company_name = r.get("company_name") or company_symbol
                    has_fda, rows = fda_recent_activity_for_company(company_name, days=lookback_days, limit=5)
                    if has_fda:
                        for row in rows:
                            ev = _build_openfda_event(row, symbol=company_symbol)
                            _upsert_catalyst_event(ev)
                            time.sleep(FETCH_GAP_MS / 1000.0)
        except Exception:
            pass

        # Optionally ingest recent FDA approvals (last 14 days) outside hot path
        try:
            approvals = fda_recent_approvals(days=14, limit=50)
            for row in approvals:
                ev = _build_openfda_approval_event(row)
                _upsert_catalyst_event(ev)
                time.sleep(FETCH_GAP_MS / 1000.0)
        except Exception:
            pass

    except Exception as e:
        error_msg = f"ERROR: Aggressive search failed: {e}"
        print(error_msg)
        log_analysis_step("AGG_FATAL", error_msg)
    finally:
        try:
            input("\nPress ENTER to return to the main menu...")
        except Exception:
            pass

# --------------------------------------------------------------------------- #
# 3.  ENTRY-POINT
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted by user. Goodbye!")
    except Exception as e:
        print("\nFatal error: {e}")
        import traceback
        traceback.print_exc()

