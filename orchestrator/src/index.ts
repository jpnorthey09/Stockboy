import 'dotenv/config';
import axios, { AxiosInstance } from 'axios';
import Database from 'better-sqlite3';

// Env
const SLACK_WEBHOOK_URL = process.env.SLACK_WEBHOOK_URL || '';
const USER_AGENT = process.env.USER_AGENT || 'StockboyOrchestrator/1.0 (no-email@local)';
const HTTP_TIMEOUT = parseInt(process.env.HTTP_TIMEOUT || '15000', 10);
const FETCH_GAP_MS = parseInt(process.env.FETCH_GAP_MS || '300', 10);
const POLL_INTERVAL_MS = parseInt(process.env.POLL_INTERVAL_MS || '0', 10); // 0 = single run
const TICKERS = (process.env.TICKERS || '').split(',').map(s => s.trim()).filter(Boolean);
const KEYWORDS = (process.env.KEYWORDS || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean);

// HTTP client
const http: AxiosInstance = axios.create({
  timeout: HTTP_TIMEOUT,
  headers: { 'User-Agent': USER_AGENT }
});

// SQLite setup
const db = new Database('events.db');
db.exec(`
  CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    ticker TEXT,
    title TEXT,
    url TEXT,
    ts INTEGER NOT NULL,
    raw JSON
  );
`);

// Unified Event schema
type Event = {
  id: string;        // stable hash
  source: string;    // e.g., 'openfda', 'sec', 'press', etc.
  ticker?: string;   // normalized ticker if applicable
  title: string;     // concise description
  url?: string;      // source URL
  ts: number;        // epoch ms
  raw?: unknown;     // original payload
};

// Utilities
const sleep = (ms: number) => new Promise(res => setTimeout(res, ms));

function upsertEvent(ev: Event): boolean {
  const stmt = db.prepare('INSERT OR IGNORE INTO events (id, source, ticker, title, url, ts, raw) VALUES (?, ?, ?, ?, ?, ?, ?)');
  const info = stmt.run(ev.id, ev.source, ev.ticker || null, ev.title, ev.url || null, ev.ts, JSON.stringify(ev.raw || null));
  return info.changes > 0;
}

async function slackNotify(ev: Event) {
  if (!SLACK_WEBHOOK_URL) return;
  try {
    await axios.post(SLACK_WEBHOOK_URL, {
      text: `New ${ev.source} event${ev.ticker ? ' for ' + ev.ticker : ''}: ${ev.title}\n${ev.url || ''}`
    });
  } catch {}
}

// Normalizers
function hashId(parts: string[]): string {
  const data = parts.join('|');
  let h = 0; for (let i = 0; i < data.length; i++) { h = (h * 31 + data.charCodeAt(i)) >>> 0; }
  return 'e_' + h.toString(16);
}

// OpenFDA (Drugs@FDA) — approvals and actions
// Docs: https://api.fda.gov/drug/drugsfda.json
async function fetchOpenFDARecent(limit = 25): Promise<Event[]> {
  const events: Event[] = [];
  const now = Date.now();
  const fromDate = new Date(now - 90 * 24 * 3600 * 1000).toISOString().slice(0, 10).replace(/-/g, '');
  const toDate = new Date(now).toISOString().slice(0, 10).replace(/-/g, '');
  // approvals within last ~90 days (try common date fields)
  const search = [
    '(products.appl_type.exact:"NDA"+OR+products.appl_type.exact:"BLA")',
    `(submission_status_date:[${fromDate}+TO+${toDate}]+OR+decision_date:[${fromDate}+TO+${toDate}])`
  ].join('+AND+');
  const url = `https://api.fda.gov/drug/drugsfda.json?search=${encodeURIComponent(search)}&limit=${limit}`;
  try {
    const r = await http.get(url);
    const results = r.data?.results || [];
    for (const row of results) {
      const company: string = row?.sponsor_name || row?.sponsor?.name || row?.openfda?.manufacturer_name?.[0] || 'Unknown';
      const appNo: string = row?.application_number || row?.application?.number || 'N/A';
      const prod = (row?.products || [])[0];
      const brand = prod?.brand_name || prod?.brand_name_base || 'Unknown';
      const dateStr: string = row?.effective_time || row?.decision_date || row?.submission_status_date || '';
      const ts = dateStr ? Date.parse(dateStr) || now : now;
      const title = `FDA action: ${brand} (${appNo}) by ${company}`;
      const id = hashId(['openfda', appNo, brand, dateStr]);
      events.push({ id, source: 'openfda', title, ts, raw: row });
    }
  } catch {}
  return events;
}

// Keyword/ticker filters
function matchesWatchlists(title: string): boolean {
  const t = title.toLowerCase();
  if (KEYWORDS.some(k => t.includes(k))) return true;
  if (TICKERS.some(tk => t.includes(tk.toLowerCase()))) return true;
  return false;
}

// Orchestrator (single run)
async function runOnce() {
  const batches: Event[][] = [];
  batches.push(await fetchOpenFDARecent(50));

  // Flatten, filter by watchlists, dedup insert, notify
  const flat = batches.flat().filter(ev => matchesWatchlists(ev.title));
  for (const ev of flat) {
    if (upsertEvent(ev)) {
      await slackNotify(ev);
      await sleep(FETCH_GAP_MS);
    }
  }
  console.log(`Processed ${flat.length} watched events.`);
}

// Entry with optional polling
async function mainLoop() {
  do {
    try {
      await runOnce();
    } catch (err) {
      console.error('Run failed:', err);
    }
    if (!POLL_INTERVAL_MS || POLL_INTERVAL_MS <= 0) break;
    await sleep(POLL_INTERVAL_MS);
  } while (true);
}

mainLoop().then(() => process.exit(0));


