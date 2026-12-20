import {
  JOB_STATES,
  backoffMs,
  classifyFailure,
  createJob,
  fingerprintSnapshot,
  isCircuitOpen,
  mergeJobs,
  recordRequest,
  retryAfterMs,
  stateForCategory,
  validateSeatCapture,
} from './collectionEngine.js';

const DEFAULT_API = 'http://127.0.0.1:8000/api/v1';
const DEFAULT_LAYOUT_URL = 'http://127.0.0.1:5173/data/real_room_layouts.json';
const CRAWL_ALARM = 'cgv-wb-crawl-timeout';
const NEXT_ALARM = 'cgv-wb-crawl-next';
const PERIODIC_ALARM = 'cgv-wb-crawl-periodic';
const REMOTE_ALARM = 'cgv-wb-crawl-remote';
const RESUME_ALARM = 'cgv-wb-crawl-resume';
const BATCH_ALARM = 'cgv-wb-crawl-batch';
const MIN_DELAY_MS = 8000;
const MAX_DELAY_MS = 15000;
const BATCH_SIZE = 20;
const MIN_BATCH_BREAK_MS = 60000;
const MAX_BATCH_BREAK_MS = 90000;
const PAGE_TIMEOUT_MS = 20000;
const CYCLE_MINUTES = 240;
const REMOTE_CYCLE_MINUTES = 60;
// 0 means the complete discovered regional queue. The scheduler still applies
// pacing and batch breaks; this only removes the artificial queue truncation.
const MAX_ITEMS_PER_CYCLE = 0;
const LOOKBACK_HOURS = 2;
const LOOKAHEAD_HOURS = 48;
const SUCCESS_TTL_MS = 25 * 60 * 1000;
const BLOCK_COOLDOWN_MS = 15 * 60 * 1000;
const REGION_SCOPE = 'hcm';

let crawlState = {
  running: false,
  queue: [],
  index: 0,
  current: null,
  completed: 0,
  failed: 0,
  skipped: 0,
  total: 0,
  lastError: null,
  startedAt: null,
  nextAt: null,
  currentTabId: null,
  automatic: false,
  lastCycleAt: null,
  cycle: 0,
  blockedUntil: null,
  paused: false,
  cinemaStats: {},
  recentSuccess: {},
  lastCursor: 0,
  batchCount: 0,
  jobs: {},
  scheduler: {
    totalRequests: 0,
    errors: {},
    circuits: {},
    maxConcurrent: 1,
    intervalMs: 8000,
    paused: false,
    adaptive: { delayMultiplier: 1, consecutiveSuccesses: 0, consecutiveFailures: 0, averageLatencyMs: 0 },
  },
  diagnostics: [],
  lastSuccessfulCollection: null,
  scope: REGION_SCOPE,
};
let currentTabId = null;
let finishing = false;

const stateReady = chrome.storage.local.get('crawlState').then(async ({ crawlState: saved }) => {
  if (!saved || typeof saved !== 'object') return;
  crawlState = { ...crawlState, ...saved };
  currentTabId = Number.isInteger(saved.currentTabId) ? saved.currentTabId : null;
  if (saved.scope !== REGION_SCOPE) {
    crawlState = { ...crawlState, running: false, paused: false, queue: [], index: 0, current: null, total: 0, lastError: null, lastCursor: 0, scope: REGION_SCOPE };
    await chrome.storage.local.set({ crawlState });
  }
});

const randomDelay = (multiplier = 1) => {
  const min = Math.round(MIN_DELAY_MS * multiplier);
  const max = Math.round(MAX_DELAY_MS * multiplier);
  return min + Math.floor(Math.random() * Math.max(1, max - min));
};
const randomBatchBreak = () => MIN_BATCH_BREAK_MS + Math.floor(Math.random() * (MAX_BATCH_BREAK_MS - MIN_BATCH_BREAK_MS));
const apiUrl = (api) => String(api || DEFAULT_API).replace(/\/$/, '');

async function persistState() {
  crawlState.currentTabId = currentTabId;
  await chrome.storage.local.set({ crawlState });
}

async function loadSettings() {
  return chrome.storage.local.get({ api: DEFAULT_API, layoutUrl: DEFAULT_LAYOUT_URL });
}

function appendDiagnostic(record) {
  const safeRecord = { ...record, timestamp: record.timestamp || new Date().toISOString() };
  crawlState.scheduler = recordRequest(crawlState.scheduler || {}, safeRecord);
  crawlState.diagnostics = [...(crawlState.diagnostics || []), safeRecord].slice(-200);
}

function updateAdaptivePacing(success, durationMs = 0, category = null) {
  const current = crawlState.scheduler?.adaptive || {
    delayMultiplier: 1,
    consecutiveSuccesses: 0,
    consecutiveFailures: 0,
    averageLatencyMs: 0,
  };
  const next = { ...current };
  next.averageLatencyMs = current.averageLatencyMs
    ? Math.round(current.averageLatencyMs * 0.8 + Number(durationMs || 0) * 0.2)
    : Math.round(Number(durationMs || 0));
  if (success) {
    next.consecutiveSuccesses += 1;
    next.consecutiveFailures = 0;
    if (next.consecutiveSuccesses >= 5 && next.averageLatencyMs < 6000) {
      next.delayMultiplier = Math.max(0.9, Number(current.delayMultiplier || 1) - 0.05);
    }
  } else {
    next.consecutiveFailures += 1;
    next.consecutiveSuccesses = 0;
    next.delayMultiplier = Math.min(2, Number(current.delayMultiplier || 1) + (category === 'WAF_CHALLENGE' ? 0.35 : 0.15));
  }
  crawlState.scheduler = { ...(crawlState.scheduler || {}), adaptive: next };
}

async function getJson(url, endpoint = 'discovery') {
  const started = performance.now();
  if (isCircuitOpen(crawlState.scheduler || {}, endpoint)) {
    const error = new Error(`Circuit open for ${endpoint}`);
    error.category = 'CIRCUIT_OPEN';
    appendDiagnostic({ endpoint, status: 0, durationMs: 0, responseSize: 0, errorCategory: error.category, url: new URL(url).pathname });
    throw error;
  }
  try {
    const response = await fetch(url, { headers: { Accept: 'application/json' } });
    const body = await response.text();
    const durationMs = Math.round(performance.now() - started);
    const category = response.ok ? 'NONE' : classifyFailure({ status: response.status, body });
    appendDiagnostic({ endpoint, status: response.status, durationMs, responseSize: body.length, errorCategory: category, url: new URL(url).pathname });
    if (!response.ok) {
      const error = new Error(`${response.status} ${response.statusText}: ${url}`);
      error.status = response.status;
      error.category = category;
      error.retryAfterMs = retryAfterMs(response.headers);
      throw error;
    }
    try {
      return JSON.parse(body);
    } catch (error) {
      const malformed = new Error(`Malformed JSON response: ${url}`);
      malformed.category = 'MALFORMED_RESPONSE';
      throw malformed;
    }
  } catch (error) {
    if (!error.category) {
      error.category = classifyFailure(error);
      appendDiagnostic({ endpoint, status: 0, durationMs: Math.round(performance.now() - started), responseSize: 0, errorCategory: error.category, url: new URL(url).pathname });
    }
    throw error;
  }
}

function parseShowtimeDate(date, item) {
  const time = String(item.start_time || item.startTime || '').trim().slice(0, 5);
  if (!/^\d{2}:\d{2}$/.test(time)) return null;
  const parsed = new Date(`${date}T${time}:00`);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function normalizeCinemaId(value) {
  return String(value || '').trim().padStart(3, '0');
}

function isPriorityCity(city) {
  const normalized = String(city || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  return normalized.includes('ha noi') || normalized.includes('ho chi minh') || normalized.includes('tp.hcm');
}

function isHanoiCity(city) {
  const normalized = String(city || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  return normalized.includes('ha noi');
}

function isHcmCity(city) {
  const normalized = String(city || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  return normalized.includes('ho chi minh') || normalized.includes('tp.hcm') || normalized.includes('tp hcm');
}

async function discoverQueue(api, dates, cursorStart = 0, scope = 'priority', recentSuccess = {}) {
  const [cinemasResponse, layouts] = await Promise.all([
    getJson(`${api}/cinemas`),
    getJson((await loadSettings()).layoutUrl || DEFAULT_LAYOUT_URL),
  ]);
  const cinemas = cinemasResponse?.data?.items || [];
  const queue = [];
  const seen = new Set();
  const now = new Date();
  const windowStart = new Date(now.getTime() - LOOKBACK_HOURS * 3600000);
  const windowEnd = new Date(now.getTime() + LOOKAHEAD_HOURS * 3600000);

  for (const cinema of cinemas) {
    const cinemaId = normalizeCinemaId(cinema.cinema_id || cinema.id);
    const priority = isPriorityCity(cinema.city);
    if (scope === 'hanoi' && !isHanoiCity(cinema.city)) continue;
    if (scope === 'hcm' && !isHcmCity(cinema.city)) continue;
    if (scope === 'major' && !priority) continue;
    if (scope === 'priority' && !priority) continue;
    if (scope === 'remote' && priority) continue;
    const roomMap = layouts?.[cinemaId]?.rooms || layouts?.[String(cinema.cinema_id || cinema.id)]?.rooms || {};
    if (!cinemaId || !Object.keys(roomMap).length) continue;
    for (const date of dates) {
      let response;
      try {
        response = await getJson(`${api}/showtimes/by-cinema/${encodeURIComponent(cinemaId)}?date=${encodeURIComponent(date)}`);
      } catch (error) {
        console.debug('[CGV-WB] showtime discovery failed', cinemaId, date, error);
        continue;
      }
      for (const item of response?.data?.items || []) {
        const sessionId = String(item.session_id || item.id || '').trim();
        const roomName = String(item.room_name || item.roomName || '').trim();
        const roomKey = Object.keys(roomMap).find((key) => key.toLowerCase() === roomName.toLowerCase());
        const showtimeAt = parseShowtimeDate(date, item);
        if (!sessionId || !roomKey || !showtimeAt || showtimeAt < windowStart || showtimeAt > windowEnd) continue;
        const key = `${cinemaId}|${sessionId}|${date}`;
        if (seen.has(key)) continue;
        const lastSuccess = Number(recentSuccess[key] || 0);
        if (lastSuccess && Date.now() - lastSuccess < SUCCESS_TTL_MS) continue;
        seen.add(key);
        queue.push({
          key,
          cinemaId,
          cinemaName: cinema.cinema_name || cinema.name || cinemaId,
          sessionId,
          showDate: date,
          roomName: roomKey,
          city: cinema.city || null,
          regionPriority: priority ? 0 : 1,
          showtimeAt: showtimeAt.toISOString(),
          url: `https://www.cgv.vn/default/cinemas/booking/tickets/site/${encodeURIComponent(cinemaId)}/seq/${encodeURIComponent(sessionId)}/dy/${date.replaceAll('-', '')}`,
        });
      }
    }
  }
  queue.sort((a, b) => new Date(a.showtimeAt) - new Date(b.showtimeAt));
  const byCinema = new Map();
  for (const item of queue) {
    if (!byCinema.has(item.cinemaId)) byCinema.set(item.cinemaId, []);
    byCinema.get(item.cinemaId).push(item);
  }
  const cinemaIds = [...byCinema.keys()].sort();
  const selected = [];
  const queueLimit = MAX_ITEMS_PER_CYCLE > 0 ? MAX_ITEMS_PER_CYCLE : Number.POSITIVE_INFINITY;
  const start = cinemaIds.length ? Math.max(0, cursorStart) % cinemaIds.length : 0;
  let nextCursor = start;
  for (let offset = 0; offset < cinemaIds.length && selected.length < queueLimit; offset += 1) {
    const cinemaIndex = (start + offset) % cinemaIds.length;
    const items = byCinema.get(cinemaIds[cinemaIndex]) || [];
    const remaining = queueLimit - selected.length;
    selected.push(...items.slice(0, remaining));
    if (selected.length >= queueLimit && items.length > remaining) {
      nextCursor = cinemaIndex;
      break;
    }
    nextCursor = (cinemaIndex + 1) % cinemaIds.length;
  }
  return {
    queue: selected,
    nextCursor,
  };
}

async function ensurePeriodicAlarm() {
  const { automatic = true } = await chrome.storage.local.get({ automatic: true });
  if (automatic) {
    chrome.alarms.create(PERIODIC_ALARM, { periodInMinutes: CYCLE_MINUTES });
    chrome.alarms.clear(REMOTE_ALARM);
  }
}

async function closeCurrentTab() {
  if (currentTabId === null) return;
  const tabId = currentTabId;
  currentTabId = null;
  crawlState.currentTabId = null;
  chrome.alarms.clear(CRAWL_ALARM);
  chrome.alarms.clear(NEXT_ALARM);
  chrome.alarms.clear(BATCH_ALARM);
  try { await chrome.tabs.remove(tabId); } catch { /* already closed */ }
}

async function finishCurrent(success, error = null, kind = 'failed', metadata = {}) {
  if (!crawlState.running || finishing) return;
  finishing = true;
  try {
    const finishedItem = crawlState.current;
    if (success) crawlState.completed += 1;
    else if (kind === 'skipped') crawlState.skipped += 1;
    else crawlState.failed += 1;
    if (error && kind !== 'skipped') crawlState.lastError = String(error.message || error);
    const durationMs = metadata.durationMs || (finishedItem?.startedAt ? Date.now() - finishedItem.startedAt : 0);
    updateAdaptivePacing(success, durationMs, metadata.errorCategory || error?.category || null);
    if (finishedItem?.key) {
      const currentJob = crawlState.jobs?.[finishedItem.key] || createJob(finishedItem);
      const category = metadata.errorCategory || error?.category || (success ? null : classifyFailure(error || {}));
      const nextState = success ? JOB_STATES.COMPLETED : stateForCategory(category || 'UNKNOWN');
      const retryCount = success ? currentJob.retryCount : currentJob.retryCount + 1;
      crawlState.jobs = {
        ...(crawlState.jobs || {}),
        [finishedItem.key]: {
          ...currentJob,
          state: nextState,
          lastExecutionAt: new Date().toISOString(),
          retryCount,
          errorCategory: category,
          nextScheduledAt: success || nextState === JOB_STATES.ACCESS_DENIED
            ? null
            : new Date(Date.now() + (metadata.retryAfterMs || backoffMs(retryCount))).toISOString(),
          dataFingerprint: metadata.fingerprint || currentJob.dataFingerprint,
          updatedAt: new Date().toISOString(),
        },
      };
    }
    if (finishedItem?.key && success) {
      crawlState.recentSuccess = { ...(crawlState.recentSuccess || {}), [finishedItem.key]: Date.now() };
    }
    if (finishedItem?.cinemaId) {
      const previous = crawlState.cinemaStats?.[finishedItem.cinemaId] || {
        cinemaId: finishedItem.cinemaId,
        cinemaName: finishedItem.cinemaName || finishedItem.cinemaId,
        city: finishedItem.city || '',
        successCount: 0,
        skippedCount: 0,
        failedCount: 0,
        lastSuccessAt: null,
      };
      if (success) {
        previous.successCount += 1;
        previous.lastSuccessAt = new Date().toISOString();
        previous.lastStatus = 'success';
        previous.lastSessionId = finishedItem.sessionId;
        crawlState.lastSuccessfulCollection = new Date().toISOString();
      } else if (kind === 'skipped') {
        previous.skippedCount += 1;
        previous.lastStatus = 'no-seatmap';
      } else {
        previous.failedCount += 1;
        previous.lastStatus = 'failed';
      }
      previous.lastAttemptAt = new Date().toISOString();
      crawlState.cinemaStats = { ...(crawlState.cinemaStats || {}), [finishedItem.cinemaId]: previous };
    }
    crawlState.current = null;
    crawlState.batchCount = (crawlState.batchCount || 0) + 1;
    chrome.alarms.clear(CRAWL_ALARM);

    if (crawlState.index >= crawlState.queue.length) {
      crawlState.running = false;
      crawlState.nextAt = null;
      await closeCurrentTab();
      await persistState();
    } else if (crawlState.batchCount >= BATCH_SIZE) {
      crawlState.batchCount = 0;
      crawlState.nextAt = Date.now() + randomBatchBreak();
      await persistState();
      chrome.alarms.create(BATCH_ALARM, { when: crawlState.nextAt });
    } else {
      crawlState.nextAt = Date.now() + randomDelay(crawlState.scheduler?.adaptive?.delayMultiplier || 1);
      await persistState();
      chrome.alarms.create(NEXT_ALARM, { when: crawlState.nextAt });
    }
  } finally {
    finishing = false;
  }
}

async function processNext() {
  if (!crawlState.running) return;
  if (crawlState.index >= crawlState.queue.length) {
    crawlState.running = false;
    crawlState.current = null;
    await persistState();
    return;
  }
  const item = crawlState.queue[crawlState.index++];
  crawlState.current = { ...item, startedAt: Date.now() };
  const currentJob = crawlState.jobs?.[item.key] || createJob(item);
  crawlState.jobs = {
    ...(crawlState.jobs || {}),
    [item.key]: { ...currentJob, state: JOB_STATES.RUNNING, lastExecutionAt: new Date().toISOString(), updatedAt: new Date().toISOString() },
  };
  await persistState();
  try {
    chrome.alarms.clear(CRAWL_ALARM);
    if (currentTabId !== null) {
      try {
        await chrome.tabs.get(currentTabId);
        await chrome.tabs.update(currentTabId, { url: item.url, active: false });
      } catch {
        currentTabId = null;
        crawlState.currentTabId = null;
      }
    }
    if (currentTabId === null) {
      const tab = await chrome.tabs.create({ url: item.url, active: false });
      currentTabId = tab.id;
    }
    crawlState.currentTabId = currentTabId;
    await persistState();
    chrome.alarms.create(CRAWL_ALARM, { when: Date.now() + PAGE_TIMEOUT_MS });
  } catch (error) {
    await finishCurrent(false, error);
  }
}

async function startCrawl({ dates, automatic = false, scope = 'hcm' } = {}) {
  if (crawlState.running) return crawlState;
  if (crawlState.blockedUntil && Date.now() < new Date(crawlState.blockedUntil).getTime()) {
    return crawlState;
  }
  const settings = await loadSettings();
  const api = apiUrl(settings.api);
  const today = new Date();
  const iso = (date) => date.toISOString().slice(0, 10);
  const targetDates = Array.isArray(dates) && dates.length
    ? dates
    : [iso(today), iso(new Date(today.getTime() + 86400000))];
  const cycle = (Number(crawlState.cycle) || 0) + 1;
  const cinemaStats = crawlState.cinemaStats || {};
  const recentSuccess = Object.fromEntries(
    Object.entries(crawlState.recentSuccess || {}).filter(([, timestamp]) => Date.now() - Number(timestamp) < SUCCESS_TTL_MS)
  );
  const discovered = await discoverQueue(api, targetDates, crawlState.lastCursor || 0, scope, recentSuccess);
  const queue = discovered.queue;
  const jobs = mergeJobs(queue, crawlState.jobs || {});
  crawlState = {
    running: true,
    queue,
    index: 0,
    current: null,
    completed: 0,
    failed: 0,
    skipped: 0,
    total: queue.length,
    lastError: queue.length ? null : 'Không tìm thấy suất chiếu phù hợp với real_room_layouts.json',
    startedAt: new Date().toISOString(),
    nextAt: null,
    currentTabId: null,
    automatic: Boolean(automatic),
    lastCycleAt: new Date().toISOString(),
    cycle,
    scope,
    blockedUntil: null,
    paused: false,
    cinemaStats,
    recentSuccess,
    lastCursor: discovered.nextCursor,
    batchCount: 0,
    jobs,
    scheduler: crawlState.scheduler || {
      totalRequests: 0, errors: {}, circuits: {}, maxConcurrent: 1, intervalMs: MIN_DELAY_MS, paused: false,
      adaptive: { delayMultiplier: 1, consecutiveSuccesses: 0, consecutiveFailures: 0, averageLatencyMs: 0 },
    },
    diagnostics: crawlState.diagnostics || [],
    lastSuccessfulCollection: crawlState.lastSuccessfulCollection || null,
  };
  await persistState();
  await processNext();
  return crawlState;
}

async function stopCrawl() {
  await stateReady;
  crawlState.running = false;
  crawlState.current = null;
  crawlState.nextAt = null;
  crawlState.paused = false;
  crawlState.blockedUntil = null;
  crawlState.scheduler = { ...(crawlState.scheduler || {}), paused: false };
  await closeCurrentTab();
  chrome.alarms.clear(NEXT_ALARM);
  chrome.alarms.clear(BATCH_ALARM);
  chrome.alarms.clear(RESUME_ALARM);
  await persistState();
  return crawlState;
}

async function pauseCrawl() {
  await stateReady;
  if (crawlState.running && crawlState.current) {
    crawlState.index = Math.max(0, crawlState.index - 1);
    const job = crawlState.jobs?.[crawlState.current.key];
    if (job) crawlState.jobs[crawlState.current.key] = { ...job, state: JOB_STATES.PENDING, nextScheduledAt: new Date().toISOString() };
  }
  crawlState.running = false;
  crawlState.current = null;
  crawlState.paused = true;
  crawlState.nextAt = null;
  crawlState.scheduler = { ...(crawlState.scheduler || {}), paused: true };
  await closeCurrentTab();
  chrome.alarms.clear(NEXT_ALARM);
  chrome.alarms.clear(BATCH_ALARM);
  await persistState();
  return crawlState;
}

async function resumeCrawl() {
  await stateReady;
  if (!crawlState.paused || (crawlState.blockedUntil && Date.now() < new Date(crawlState.blockedUntil).getTime())) return crawlState;
  crawlState.running = true;
  crawlState.paused = false;
  crawlState.scheduler = { ...(crawlState.scheduler || {}), paused: false };
  await persistState();
  await processNext();
  return crawlState;
}

async function retryEligibleJobs() {
  await stateReady;
  const eligible = new Set(Object.values(crawlState.jobs || {})
    .filter((job) => [JOB_STATES.RETRY_WAIT, JOB_STATES.FAILED].includes(job.state))
    .map((job) => job.id));
  crawlState.queue = (crawlState.queue || []).filter((item) => eligible.has(item.key));
  crawlState.queue.forEach((item) => {
    crawlState.jobs[item.key] = { ...crawlState.jobs[item.key], state: JOB_STATES.PENDING, errorCategory: null, nextScheduledAt: new Date().toISOString() };
  });
  crawlState.index = 0;
  crawlState.completed = 0;
  crawlState.failed = 0;
  crawlState.skipped = 0;
  crawlState.total = crawlState.queue.length;
  crawlState.paused = false;
  crawlState.running = crawlState.queue.length > 0;
  await persistState();
  if (crawlState.running) await processNext();
  return crawlState;
}

async function handleAlarm(alarm) {
  await stateReady;
  if (alarm.name === CRAWL_ALARM && crawlState.running) {
    await finishCurrent(false, 'Trang CGV không trả seatmap trong thời gian chờ');
  } else if ((alarm.name === NEXT_ALARM || alarm.name === BATCH_ALARM) && crawlState.running) {
    crawlState.nextAt = null;
    try { await processNext(); } catch (error) { await finishCurrent(false, error); }
  } else if ((alarm.name === PERIODIC_ALARM || alarm.name === REMOTE_ALARM) && !crawlState.running && !crawlState.paused) {
    const { automatic } = await chrome.storage.local.get({ automatic: true });
    if (automatic && alarm.name === PERIODIC_ALARM) await startCrawl({ automatic: true, scope: 'hcm' });
  } else if (alarm.name === RESUME_ALARM && crawlState.paused && !crawlState.running) {
    crawlState.paused = false;
    crawlState.blockedUntil = null;
    crawlState.running = true;
    crawlState.lastError = null;
    crawlState.scheduler = { ...(crawlState.scheduler || {}), paused: false };
    await persistState();
    await processNext();
  }
}

chrome.alarms.onAlarm.addListener((alarm) => {
  handleAlarm(alarm).catch((error) => console.debug('[CGV-WB] alarm handler failed', error));
});

chrome.runtime.onInstalled.addListener(() => ensurePeriodicAlarm());
ensurePeriodicAlarm();

chrome.tabs.onRemoved.addListener((tabId) => {
  if (tabId !== currentTabId || !crawlState.running) return;
  currentTabId = null;
  chrome.alarms.clear(CRAWL_ALARM);
  finishCurrent(false, 'Tab CGV bị đóng trước khi nhận seatmap');
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type === 'start-crawl') {
    stateReady.then(() => startCrawl(message)).then(sendResponse).catch((error) => sendResponse({ error: String(error.message || error) }));
    return true;
  }
  if (message?.type === 'stop-crawl') {
    stopCrawl().then(sendResponse);
    return true;
  }
  if (message?.type === 'pause-crawl') {
    pauseCrawl().then(sendResponse);
    return true;
  }
  if (message?.type === 'resume-crawl') {
    resumeCrawl().then(sendResponse);
    return true;
  }
  if (message?.type === 'retry-eligible') {
    retryEligibleJobs().then(sendResponse);
    return true;
  }
  if (message?.type === 'set-auto-crawl') {
    const automatic = Boolean(message.enabled);
    chrome.storage.local.set({ automatic }).then(() => {
      if (automatic) ensurePeriodicAlarm();
      else {
        chrome.alarms.clear(PERIODIC_ALARM);
        chrome.alarms.clear(REMOTE_ALARM);
      }
      sendResponse({ automatic });
    });
    return true;
  }
  if (message?.type === 'get-auto-crawl') {
    chrome.storage.local.get({ automatic: true }).then(sendResponse);
    return true;
  }
  if (message?.type === 'seatmap-unavailable') {
    if (crawlState.running && crawlState.current && sender.tab?.id === currentTabId) {
      finishCurrent(false, null, 'skipped');
    }
    return false;
  }
  if (message?.type === 'crawl-blocked') {
    if (crawlState.running && crawlState.current && sender.tab?.id === currentTabId) {
      const blockedItem = crawlState.current;
      crawlState.blockedUntil = new Date(Date.now() + BLOCK_COOLDOWN_MS).toISOString();
      crawlState.lastError = 'CGV từ chối request; crawler tạm dừng 15 phút rồi tự resume';
      crawlState.running = false;
      crawlState.paused = true;
      crawlState.scheduler = { ...(crawlState.scheduler || {}), paused: true };
      crawlState.index = Math.max(0, crawlState.index - 1);
      crawlState.current = null;
      if (blockedItem.key) {
        const currentJob = crawlState.jobs?.[blockedItem.key] || createJob(blockedItem);
        crawlState.jobs = {
          ...(crawlState.jobs || {}),
          [blockedItem.key]: {
            ...currentJob,
            state: JOB_STATES.ACCESS_DENIED,
            errorCategory: 'WAF_CHALLENGE',
            lastExecutionAt: new Date().toISOString(),
            nextScheduledAt: null,
            updatedAt: new Date().toISOString(),
          },
        };
      }
      appendDiagnostic({ endpoint: 'cgv-seatmap', status: 403, durationMs: 0, responseSize: 0, errorCategory: 'WAF_CHALLENGE', url: 'booking/tickets' });
      closeCurrentTab().then(persistState);
      chrome.alarms.create(RESUME_ALARM, { when: Date.now() + BLOCK_COOLDOWN_MS });
    }
    return false;
  }
  if (message?.type === 'auth-expired') {
    if (crawlState.running && sender.tab?.id === currentTabId) {
      const expiredItem = crawlState.current;
      crawlState.running = false;
      crawlState.paused = true;
      crawlState.scheduler = { ...(crawlState.scheduler || {}), paused: true };
      crawlState.lastError = 'CGV session/authentication expired; manual login required';
      if (expiredItem?.key) {
        const currentJob = crawlState.jobs?.[expiredItem.key] || createJob(expiredItem);
        crawlState.jobs = { ...(crawlState.jobs || {}), [expiredItem.key]: {
          ...currentJob, state: JOB_STATES.ACCESS_DENIED, errorCategory: 'AUTH_EXPIRED',
          lastExecutionAt: new Date().toISOString(), nextScheduledAt: null,
        } };
      }
      appendDiagnostic({ endpoint: 'cgv-seatmap', status: 401, durationMs: 0, responseSize: 0, errorCategory: 'AUTH_EXPIRED', jobId: expiredItem?.key || null });
      closeCurrentTab().then(persistState);
    }
    return false;
  }
  if (message?.type === 'get-crawl-state') {
    stateReady.then(() => sendResponse(crawlState));
    return true;
  }
  if (message?.type !== 'capture-seat-map') return false;

  const api = apiUrl(message.api || DEFAULT_API);
  const validation = validateSeatCapture(message.payload);
  if (!validation.valid) {
    const error = new Error(`Invalid seat capture: ${validation.errors.join(', ')}`);
    error.category = 'MALFORMED_RESPONSE';
    if (crawlState.running && crawlState.current && sender.tab?.id === currentTabId) finishCurrent(false, error);
    return false;
  }
  const captureFingerprint = fingerprintSnapshot(message.payload);
  const currentJob = crawlState.current?.key ? crawlState.jobs?.[crawlState.current.key] : null;
  if (currentJob?.dataFingerprint && currentJob.dataFingerprint === captureFingerprint) {
    appendDiagnostic({ endpoint: 'seatmap-captures', status: 304, durationMs: 0, responseSize: 0, errorCategory: 'NONE', jobId: message.payload?.session_id });
    if (crawlState.running && crawlState.current && sender.tab?.id === currentTabId) {
      finishCurrent(true, null, 'success', { fingerprint: captureFingerprint, durationMs: Date.now() - crawlState.current.startedAt });
    }
    return false;
  }
  const started = performance.now();
  fetch(`${api}/seatmap-captures`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(message.payload),
  })
    .then(async (response) => {
      const body = await response.text();
      const category = response.ok ? 'NONE' : classifyFailure({ status: response.status, body });
      appendDiagnostic({ endpoint: 'seatmap-captures', status: response.status, durationMs: Math.round(performance.now() - started), responseSize: body.length, errorCategory: category, jobId: message.payload?.session_id });
      if (!response.ok) {
        const error = new Error(`capture API ${response.status}`);
        error.status = response.status;
        error.category = category;
        throw error;
      }
      if (crawlState.running && crawlState.current && sender.tab?.id === currentTabId) {
        return finishCurrent(true, null, 'success', { fingerprint: captureFingerprint, durationMs: Math.round(performance.now() - started) });
      }
      return null;
    })
    .catch((error) => {
      if (crawlState.running && crawlState.current && sender.tab?.id === currentTabId) finishCurrent(false, error);
      else console.debug('[CGV-WB] local capture unavailable', error);
    });
  return false;
});
