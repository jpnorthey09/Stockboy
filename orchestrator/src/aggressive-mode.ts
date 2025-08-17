import 'dotenv/config';
import fetch from 'node-fetch';
import RSSParser from 'rss-parser';
import Database from 'better-sqlite3';
import cron from 'node-cron';
import CryptoJS from 'crypto-js';

// ==== Types ====
type CatalystSource = 'openfda_approvals'|'federalregister_fda'|'clinicaltrials'|'sec_filings'|'pr_rss'|'asx_announcements';
interface CatalystEvent {
  id: string; nativeId: string; source: CatalystSource; symbol?: string;
  title: string; summary?: string; url: string; eventType: string; eventTime: string;
  confidence: number; tags: string[]; raw: any; createdAt: string;
}

// ==== Config ====
const USER_AGENT = process.env.USER_AGENT || 'AggressiveModeBot/1.0 (contact@example.com)';
const TICKERS = (process.env.TICKERS||'').split(',').map(s=>s.trim()).filter(Boolean);
const KEYWORDS = (process.env.KEYWORDS||'').toLowerCase().split(',').map(s=>s.trim()).filter(Boolean);
const SLACK_WEBHOOK_URL = process.env.SLACK_WEBHOOK_URL || '';
const FETCH_GAP_MS = Number(process.env.FETCH_GAP_MS || 300);
const HTTP_TIMEOUT = Number(process.env.HTTP_TIMEOUT || 15000);

// Very small mapping stub (extend with CIKs and aliases)
const SYMBOL_ALIASES: Record<string,string[]> = {
  'NASDAQ:MRNA': ['Moderna','MRNA'],
  'NYSE:BMY': ['Bristol Myers','Bristol-Myers','BMY'],
  'NASDAQ:TSLA': ['Tesla','TSLA'],
};

// ==== DB ====
const db = new Database('aggressive_mode.db');
db.exec(`
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY,
  nativeId TEXT,
  source TEXT,
  symbol TEXT,
  title TEXT,
  summary TEXT,
  url TEXT,
  eventType TEXT,
  eventTime TEXT,
  confidence REAL,
  tags TEXT,
  raw TEXT,
  createdAt TEXT
);
`);
const insertEvt = db.prepare(`INSERT OR IGNORE INTO events (id,nativeId,source,symbol,title,summary,url,eventType,eventTime,confidence,tags,raw,createdAt)
VALUES (@id,@nativeId,@source,@symbol,@title,@summary,@url,@eventType,@eventTime,@confidence,@tags,@raw,@createdAt)`);

// ==== Utils ====
const sleep = (ms:number)=> new Promise(r=>setTimeout(r,ms));
const sha = (s:string)=> CryptoJS.SHA256(s).toString();
const nowIso = ()=> new Date().toISOString();
const containsKeyword = (text:string)=> KEYWORDS.some(k=> text.toLowerCase().includes(k));
const guessSymbol = (text:string): string|undefined => {
  for (const [sym, aliases] of Object.entries(SYMBOL_ALIASES)) {
    if (aliases.some(a=> text.toLowerCase().includes(a.toLowerCase()))) return sym;
  }
  // naive ticker match
  const found = TICKERS.find(t=> new RegExp(`\\b${t.replace(':','\\:')}\\b`,'i').test(text));
  return found;
};

async function postSlack(e:CatalystEvent) {
  if (!SLACK_WEBHOOK_URL) return;
  const body = {
    text: `*${e.eventType}* — ${e.title}\n${e.symbol?`Symbol: ${e.symbol}\n`:''}Source: ${e.source}\nTime: ${e.eventTime}\nTags: ${e.tags.join(', ')}\n${e.url}`
  };
  await fetch(SLACK_WEBHOOK_URL, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
}

async function safeFetch(url:string, headers:any = {}) {
  const ctl = new AbortController();
  const t = setTimeout(()=>ctl.abort(), HTTP_TIMEOUT);
  try {
    const res = await fetch(url, { headers: { 'User-Agent': USER_AGENT, ...headers }, signal: ctl.signal });
    if (!res.ok) throw new Error(`HTTP ${res.status} ${res.statusText}`);
    return await res.json();
  } finally { clearTimeout(t); }
}

// ==== Fetchers ====
async function fetchOpenFDAApprovals() {
  const to = new Date();
  const from = new Date(Date.now() - 14*24*3600*1000);
  const q = `search=approval_date:[${from.toISOString().slice(0,10)}+TO+${to.toISOString().slice(0,10)}]&limit=100`;
  const url = `https://api.fda.gov/drug/drugsfda.json?${q}`;
  const data = await safeFetch(url);
  const results = (data.results||[]) as any[];
  return results.map(r => {
    const nativeId = r.application_number;
    const title = `${r.products?.[0]?.brand_name||'Drug'} — FDA Approval`;
    const eventTime = r.approval_date ? new Date(r.approval_date).toISOString() : nowIso();
    const summary = `${r.sponsor_name||''} / ${r.products?.[0]?.active_ingredients?.map((a:any)=>a.name).join(', ')||''}`.trim();
    const url = `https://api.fda.gov/drug/drugsfda.json?search=application_number:${encodeURIComponent(nativeId)}`;
    const textBlob = `${title} ${summary}`;
    const evt: CatalystEvent = {
      id: sha('openfda_approvals'+nativeId+eventTime),
      nativeId, source:'openfda_approvals', symbol: guessSymbol(textBlob),
      title, summary, url, eventType:'Approval', eventTime,
      confidence: 0.8, tags: ['FDA','Approval'], raw: r, createdAt: nowIso()
    };
    return evt;
  });
}

async function fetchFederalRegisterFDA() {
  const url = 'https://www.federalregister.gov/api/v1/documents.json?conditions[agencies][]=food-and-drug-administration&conditions[type][]=NOTICE&order=newest&per_page=100';
  const data = await safeFetch(url);
  return (data.results||[]).map((d:any)=>{
    const nativeId = d.document_number; const title = d.title; const eventTime = new Date(d.publication_date).toISOString();
    const textBlob = `${title}`;
    const tags = /advisory|committee|meeting|pdufa/i.test(textBlob) ? ['AdCom','FDA'] : ['FDA'];
    const evt: CatalystEvent = {
      id: sha('federalregister_fda'+nativeId+eventTime), nativeId, source:'federalregister_fda',
      title, url: d.html_url, eventType: tags.includes('AdCom')?'AdCom Notice':'FDA Notice', eventTime,
      summary: d.excerpt || '', confidence: tags.includes('AdCom')?0.85:0.6, tags,
      raw: d, createdAt: nowIso()
    };
    evt.symbol = guessSymbol(`${title} ${evt.summary||''}`);
    return evt;
  });
}

async function fetchClinicalTrials() {
  const today = new Date();
  const end = new Date(Date.now()+60*24*3600*1000);
  const q = `filter.overallStatus=Active%2C%20not%20recruiting,Recruiting&filter.phase=Phase%202,Phase%203&filter.primaryCompletionDateStart=${today.toISOString().slice(0,10)}&filter.primaryCompletionDateEnd=${end.toISOString().slice(0,10)}&pageSize=100`;
  const url = `https://clinicaltrials.gov/api/v2/studies?${q}`;
  const data = await safeFetch(url);
  const studies = data.studies || [];
  return studies.map((s:any)=>{
    const id = s.protocolSection?.identificationModule?.nctId || s.studyId || Math.random().toString();
    const title = s.protocolSection?.identificationModule?.briefTitle || 'Clinical trial';
    const pcd = s.statusModule?.primaryCompletionDateStruct?.date || today.toISOString().slice(0,10);
    const eventTime = new Date(pcd).toISOString();
    const url = `https://clinicaltrials.gov/study/${id}`;
    const phase = (s.designModule?.phaseList||[]).join(',');
    const evt: CatalystEvent = {
      id: sha('clinicaltrials'+id+eventTime), nativeId: id, source:'clinicaltrials',
      title, summary: phase, url, eventType:'Trial Milestone', eventTime,
      confidence: 0.55, tags:['Trials','Milestone'], raw: s, createdAt: nowIso()
    };
    evt.symbol = guessSymbol(title);
    return evt;
  });
}

// SEC Atom feeds (per ticker)
async function fetchSECForTicker(tick:string) {
  const url = `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${encodeURIComponent(tick)}&type=&owner=exclude&count=100&output=atom`;
  const parser = new RSSParser();
  const feed = await parser.parseURL(url);
  const entries = feed.items||[];
  return entries
    .filter(it=> /8-K|SC 13D|SC 13G|SC TO-T|S-4|425/i.test(it.title||''))
    .map(it=>{
      const nativeId = it.guid || it.link || `${tick}-${it.pubDate}`;
      const eventTime = it.pubDate ? new Date(it.pubDate).toISOString() : nowIso();
      const eventType = (/8-K/i.test(it.title||'')) ? 'SEC 8-K' : 'SEC Filing';
      const text = `${it.title} ${it.contentSnippet||''}`;
      const itemTag = (/Item\s1\.01|Item\s2\.01|Item\s1\.02|Item\s5\.02/i.exec(text)?.[0]) || '';
      const tags = ['SEC']; if (itemTag) tags.push(itemTag.replace(/\s+/g,' '));
      const evt: CatalystEvent = {
        id: sha('sec_filings'+nativeId+eventTime), nativeId, source:'sec_filings', symbol: tick,
        title: it.title||'SEC Filing', summary: it.contentSnippet||'', url: it.link||'',
        eventType: itemTag?`8-K ${itemTag}`:eventType, eventTime,
        confidence: itemTag?0.9:0.7, tags, raw: it, createdAt: nowIso()
      };
      return evt;
    });
}

async function fetchPRRSS() {
  const feeds = [
    'https://www.businesswire.com/portal/site/home/news/',
    'https://www.prnewswire.com/news-releases/news-releases-list/'
  ];
  const parser = new RSSParser();
  const out: CatalystEvent[] = [];
  for (const f of feeds) {
    try {
      const feed = await parser.parseURL(f);
      for (const it of (feed.items||[])) {
        const text = `${it.title} ${it.contentSnippet||''}`;
        if (!containsKeyword(text)) continue; // keyword gate
        const nativeId = it.guid || it.link || `${f}-${it.pubDate}`;
        const eventTime = it.pubDate ? new Date(it.pubDate).toISOString() : nowIso();
        out.push({
          id: sha('pr_rss'+nativeId+eventTime), nativeId, source:'pr_rss',
          symbol: guessSymbol(text), title: it.title||'Press release', summary: it.contentSnippet||'',
          url: it.link||'', eventType:'PR', eventTime, confidence: 0.6, tags:['PR'], raw: it, createdAt: nowIso()
        });
      }
      await sleep(FETCH_GAP_MS);
    } catch(e){ /* ignore feed errors */ }
  }
  return out;
}

async function fetchASXBestEffort() {
  // Placeholder: prefer official data services for reliability.
  return [] as CatalystEvent[];
}

// ==== Ingest & Alert ====
async function ingest(evts:CatalystEvent[]) {
  for (const e of evts) {
    try {
      insertEvt.run({ ...e, tags: JSON.stringify(e.tags), raw: JSON.stringify(e.raw) });
      // If inserted (changes === 1), alert
      if (db.prepare('SELECT changes() as c').get().c === 1) {
        await postSlack(e);
      }
    } catch (err) {
      // ignore duplicates / log others
    }
    await sleep(FETCH_GAP_MS);
  }
}

// ==== Schedules ====
async function runNow() {
  await ingest(await fetchOpenFDAApprovals());
  await ingest(await fetchFederalRegisterFDA());
  await ingest(await fetchClinicalTrials());
  for (const t of TICKERS) { await ingest(await fetchSECForTicker(t)); await sleep(FETCH_GAP_MS); }
  await ingest(await fetchPRRSS());
  await ingest(await fetchASXBestEffort());
}

// Boot + cron
runNow();
cron.schedule('*/60 * * * *', async()=>{ await ingest(await fetchOpenFDAApprovals()); });
cron.schedule('*/30 * * * *', async()=>{ await ingest(await fetchFederalRegisterFDA()); });
cron.schedule('30 6 * * *', async()=>{ await ingest(await fetchClinicalTrials()); });
cron.schedule('*/10 * * * *', async()=>{ for (const t of TICKERS) { await ingest(await fetchSECForTicker(t)); await sleep(FETCH_GAP_MS);} });
cron.schedule('*/5 * * * *', async()=>{ await ingest(await fetchPRRSS()); });
// ASX window (every 5 min). Adjust to local market hours if desired.
cron.schedule('*/5 * * * *', async()=>{ await ingest(await fetchASXBestEffort()); });

console.log('Aggressive Mode orchestrator running...');
import 'dotenv/config';
import fetch from 'node-fetch';
import RSSParser from 'rss-parser';
import Database from 'better-sqlite3';
import cron from 'node-cron';
import CryptoJS from 'crypto-js';

// ==== Types ====
type CatalystSource = 'openfda_approvals'|'federalregister_fda'|'clinicaltrials'|'sec_filings'|'pr_rss'|'asx_announcements';
interface CatalystEvent {
  id: string; nativeId: string; source: CatalystSource; symbol?: string;
  title: string; summary?: string; url: string; eventType: string; eventTime: string;
  confidence: number; tags: string[]; raw: any; createdAt: string;
}

// ==== Config ====
const USER_AGENT = process.env.USER_AGENT || 'AggressiveModeBot/1.0 (contact@example.com)';
const TICKERS = (process.env.TICKERS||'').split(',').map(s=>s.trim()).filter(Boolean);
const KEYWORDS = (process.env.KEYWORDS||'').toLowerCase().split(',').map(s=>s.trim()).filter(Boolean);
const SLACK_WEBHOOK_URL = process.env.SLACK_WEBHOOK_URL || '';
const FETCH_GAP_MS = Number(process.env.FETCH_GAP_MS || 300);
const HTTP_TIMEOUT = Number(process.env.HTTP_TIMEOUT || 15000);

// Very small mapping stub (extend with CIKs and aliases)
const SYMBOL_ALIASES: Record<string,string[]> = {
  'NASDAQ:MRNA': ['Moderna','MRNA'],
  'NYSE:BMY': ['Bristol Myers','Bristol-Myers','BMY'],
  'NASDAQ:TSLA': ['Tesla','TSLA'],
};

// ==== DB ====
const db = new Database('aggressive_mode.db');
db.exec(`
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY,
  nativeId TEXT,
  source TEXT,
  symbol TEXT,
  title TEXT,
  summary TEXT,
  url TEXT,
  eventType TEXT,
  eventTime TEXT,
  confidence REAL,
  tags TEXT,
  raw TEXT,
  createdAt TEXT
);
`);
const insertEvt = db.prepare(`INSERT OR IGNORE INTO events (id,nativeId,source,symbol,title,summary,url,eventType,eventTime,confidence,tags,raw,createdAt)
VALUES (@id,@nativeId,@source,@symbol,@title,@summary,@url,@eventType,@eventTime,@confidence,@tags,@raw,@createdAt)`);

// ==== Utils ====
const sleep = (ms:number)=> new Promise(r=>setTimeout(r,ms));
const sha = (s:string)=> CryptoJS.SHA256(s).toString();
const nowIso = ()=> new Date().toISOString();
const containsKeyword = (text:string)=> KEYWORDS.some(k=> text.toLowerCase().includes(k));
const guessSymbol = (text:string): string|undefined => {
  for (const [sym, aliases] of Object.entries(SYMBOL_ALIASES)) {
    if (aliases.some(a=> text.toLowerCase().includes(a.toLowerCase()))) return sym;
  }
  // naive ticker match
  const found = TICKERS.find(t=> new RegExp(`\\b${t.replace(':','\\:')}\\b`,'i').test(text));
  return found;
};

async function postSlack(e:CatalystEvent) {
  if (!SLACK_WEBHOOK_URL) return;
  const body = {
    text: `*${e.eventType}* — ${e.title}\n${e.symbol?`Symbol: ${e.symbol}\n`:''}Source: ${e.source}\nTime: ${e.eventTime}\nTags: ${e.tags.join(', ')}\n${e.url}`
  };
  await fetch(SLACK_WEBHOOK_URL, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
}

async function safeFetch(url:string, headers:any = {}) {
  const ctl = new AbortController();
  const t = setTimeout(()=>ctl.abort(), HTTP_TIMEOUT);
  try {
    const res = await fetch(url, { headers: { 'User-Agent': USER_AGENT, ...headers }, signal: ctl.signal });
    if (!res.ok) throw new Error(`HTTP ${res.status} ${res.statusText}`);
    return await res.json();
  } finally { clearTimeout(t); }
}

// ==== Fetchers ====
async function fetchOpenFDAApprovals() {
  const to = new Date();
  const from = new Date(Date.now() - 14*24*3600*1000);
  const q = `search=approval_date:[${from.toISOString().slice(0,10)}+TO+${to.toISOString().slice(0,10)}]&limit=100`;
  const url = `https://api.fda.gov/drug/drugsfda.json?${q}`;
  const data = await safeFetch(url);
  const results = (data.results||[]) as any[];
  return results.map(r => {
    const nativeId = r.application_number;
    const title = `${r.products?.[0]?.brand_name||'Drug'} — FDA Approval`;
    const eventTime = r.approval_date ? new Date(r.approval_date).toISOString() : nowIso();
    const summary = `${r.sponsor_name||''} / ${r.products?.[0]?.active_ingredients?.map((a:any)=>a.name).join(', ')||''}`.trim();
    const url = `https://api.fda.gov/drug/drugsfda.json?search=application_number:${encodeURIComponent(nativeId)}`;
    const textBlob = `${title} ${summary}`;
    const evt: CatalystEvent = {
      id: sha('openfda_approvals'+nativeId+eventTime),
      nativeId, source:'openfda_approvals', symbol: guessSymbol(textBlob),
      title, summary, url, eventType:'Approval', eventTime,
      confidence: 0.8, tags: ['FDA','Approval'], raw: r, createdAt: nowIso()
    };
    return evt;
  });
}

async function fetchFederalRegisterFDA() {
  const url = 'https://www.federalregister.gov/api/v1/documents.json?conditions[agencies][]=food-and-drug-administration&conditions[type][]=NOTICE&order=newest&per_page=100';
  const data = await safeFetch(url);
  return (data.results||[]).map((d:any)=>{
    const nativeId = d.document_number; const title = d.title; const eventTime = new Date(d.publication_date).toISOString();
    const textBlob = `${title}`;
    const tags = /advisory|committee|meeting|pdufa/i.test(textBlob) ? ['AdCom','FDA'] : ['FDA'];
    const evt: CatalystEvent = {
      id: sha('federalregister_fda'+nativeId+eventTime), nativeId, source:'federalregister_fda',
      title, url: d.html_url, eventType: tags.includes('AdCom')?'AdCom Notice':'FDA Notice', eventTime,
      summary: d.excerpt || '', confidence: tags.includes('AdCom')?0.85:0.6, tags,
      raw: d, createdAt: nowIso()
    };
    evt.symbol = guessSymbol(`${title} ${evt.summary||''}`);
    return evt;
  });
}

async function fetchClinicalTrials() {
  const today = new Date();
  const end = new Date(Date.now()+60*24*3600*1000);
  const q = `filter.overallStatus=Active%2C%20not%20recruiting,Recruiting&filter.phase=Phase%202,Phase%203&filter.primaryCompletionDateStart=${today.toISOString().slice(0,10)}&filter.primaryCompletionDateEnd=${end.toISOString().slice(0,10)}&pageSize=100`;
  const url = `https://clinicaltrials.gov/api/v2/studies?${q}`;
  const data = await safeFetch(url);
  const studies = data.studies || [];
  return studies.map((s:any)=>{
    const id = s.protocolSection?.identificationModule?.nctId || s.studyId || Math.random().toString();
    const title = s.protocolSection?.identificationModule?.briefTitle || 'Clinical trial';
    const pcd = s.statusModule?.primaryCompletionDateStruct?.date || today.toISOString().slice(0,10);
    const eventTime = new Date(pcd).toISOString();
    const url = `https://clinicaltrials.gov/study/${id}`;
    const phase = (s.designModule?.phaseList||[]).join(',');
    const evt: CatalystEvent = {
      id: sha('clinicaltrials'+id+eventTime), nativeId: id, source:'clinicaltrials',
      title, summary: phase, url, eventType:'Trial Milestone', eventTime,
      confidence: 0.55, tags:['Trials','Milestone'], raw: s, createdAt: nowIso()
    };
    evt.symbol = guessSymbol(title);
    return evt;
  });
}

// SEC Atom feeds (per ticker)
async function fetchSECForTicker(tick:string) {
  const url = `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${encodeURIComponent(tick)}&type=&owner=exclude&count=100&output=atom`;
  const parser = new RSSParser();
  const feed = await parser.parseURL(url);
  const entries = feed.items||[];
  return entries
    .filter(it=> /8-K|SC 13D|SC 13G|SC TO-T|S-4|425/i.test(it.title||''))
    .map(it=>{
      const nativeId = it.guid || it.link || `${tick}-${it.pubDate}`;
      const eventTime = it.pubDate ? new Date(it.pubDate).toISOString() : nowIso();
      const eventType = (/8-K/i.test(it.title||'')) ? 'SEC 8-K' : 'SEC Filing';
      const text = `${it.title} ${it.contentSnippet||''}`;
      const itemTag = (/Item\s1\.01|Item\s2\.01|Item\s1\.02|Item\s5\.02/i.exec(text)?.[0]) || '';
      const tags = ['SEC']; if (itemTag) tags.push(itemTag.replace(/\s+/g,' '));
      const evt: CatalystEvent = {
        id: sha('sec_filings'+nativeId+eventTime), nativeId, source:'sec_filings', symbol: tick,
        title: it.title||'SEC Filing', summary: it.contentSnippet||'', url: it.link||'',
        eventType: itemTag?`8-K ${itemTag}`:eventType, eventTime,
        confidence: itemTag?0.9:0.7, tags, raw: it, createdAt: nowIso()
      };
      return evt;
    });
}

async function fetchPRRSS() {
  const feeds = [
    'https://www.businesswire.com/portal/site/home/news/',
    'https://www.prnewswire.com/news-releases/news-releases-list/'
  ];
  const parser = new RSSParser();
  const out: CatalystEvent[] = [];
  for (const f of feeds) {
    try {
      const feed = await parser.parseURL(f);
      for (const it of (feed.items||[])) {
        const text = `${it.title} ${it.contentSnippet||''}`;
        if (!containsKeyword(text)) continue; // keyword gate
        const nativeId = it.guid || it.link || `${f}-${it.pubDate}`;
        const eventTime = it.pubDate ? new Date(it.pubDate).toISOString() : nowIso();
        out.push({
          id: sha('pr_rss'+nativeId+eventTime), nativeId, source:'pr_rss',
          symbol: guessSymbol(text), title: it.title||'Press release', summary: it.contentSnippet||'',
          url: it.link||'', eventType:'PR', eventTime, confidence: 0.6, tags:['PR'], raw: it, createdAt: nowIso()
        });
      }
      await sleep(FETCH_GAP_MS);
    } catch(e){ /* ignore feed errors */ }
  }
  return out;
}

async function fetchASXBestEffort() {
  // Placeholder: prefer official data services for reliability.
  return [] as CatalystEvent[];
}

// ==== Ingest & Alert ====
async function ingest(evts:CatalystEvent[]) {
  for (const e of evts) {
    try {
      insertEvt.run({ ...e, tags: JSON.stringify(e.tags), raw: JSON.stringify(e.raw) });
      // If inserted (changes === 1), alert
      if (db.prepare('SELECT changes() as c').get().c === 1) {
        await postSlack(e);
      }
    } catch (err) {
      // ignore duplicates / log others
    }
    await sleep(FETCH_GAP_MS);
  }
}

// ==== Schedules ====
async function runNow() {
  await ingest(await fetchOpenFDAApprovals());
  await ingest(await fetchFederalRegisterFDA());
  await ingest(await fetchClinicalTrials());
  for (const t of TICKERS) { await ingest(await fetchSECForTicker(t)); await sleep(FETCH_GAP_MS); }
  await ingest(await fetchPRRSS());
  await ingest(await fetchASXBestEffort());
}

// Boot + cron
runNow();
cron.schedule('*/60 * * * *', async()=>{ await ingest(await fetchOpenFDAApprovals()); });
cron.schedule('*/30 * * * *', async()=>{ await ingest(await fetchFederalRegisterFDA()); });
cron.schedule('30 6 * * *', async()=>{ await ingest(await fetchClinicalTrials()); });
cron.schedule('*/10 * * * *', async()=>{ for (const t of TICKERS) { await ingest(await fetchSECForTicker(t)); await sleep(FETCH_GAP_MS);} });
cron.schedule('*/5 * * * *', async()=>{ await ingest(await fetchPRRSS()); });
// ASX window (every 5 min). Adjust to local market hours if desired.
cron.schedule('*/5 * * * *', async()=>{ await ingest(await fetchASXBestEffort()); });

console.log('Aggressive Mode orchestrator running...');


