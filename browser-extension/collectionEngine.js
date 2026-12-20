export const JOB_STATES = Object.freeze({
  PENDING: 'PENDING',
  RUNNING: 'RUNNING',
  COMPLETED: 'COMPLETED',
  RETRY_WAIT: 'RETRY_WAIT',
  RATE_LIMITED: 'RATE_LIMITED',
  ACCESS_DENIED: 'ACCESS_DENIED',
  FAILED: 'FAILED',
});

export const ERROR_CATEGORIES = Object.freeze({
  NETWORK_TIMEOUT: 'NETWORK_TIMEOUT',
  DNS_FAILURE: 'DNS_FAILURE',
  RATE_LIMITED: 'RATE_LIMITED',
  ACCESS_DENIED: 'ACCESS_DENIED',
  AUTH_EXPIRED: 'AUTH_EXPIRED',
  SERVER_ERROR: 'SERVER_ERROR',
  MALFORMED_RESPONSE: 'MALFORMED_RESPONSE',
  WAF_CHALLENGE: 'WAF_CHALLENGE',
  UNKNOWN: 'UNKNOWN',
  CIRCUIT_OPEN: 'CIRCUIT_OPEN',
});

const TRANSIENT_CATEGORIES = new Set([
  ERROR_CATEGORIES.NETWORK_TIMEOUT,
  ERROR_CATEGORIES.DNS_FAILURE,
  ERROR_CATEGORIES.SERVER_ERROR,
]);

export function classifyFailure(input = {}) {
  const status = Number(input.status || input.response?.status || 0);
  const text = String(input.message || input.body || input.error || '').toLowerCase();
  if (status === 429 || text.includes('429') || text.includes('too many requests')) return ERROR_CATEGORIES.RATE_LIMITED;
  if (status === 401 || text.includes('login') || text.includes('unauthorized') || text.includes('session expired')) return ERROR_CATEGORIES.AUTH_EXPIRED;
  if (status === 403 || text.includes('request rejected') || text.includes('support id') || text.includes('waf')) return ERROR_CATEGORIES.WAF_CHALLENGE;
  if (status === 400 || status === 422 || text.includes('malformed') || text.includes('invalid seat')) return ERROR_CATEGORIES.MALFORMED_RESPONSE;
  if (status >= 500 && status <= 599) return ERROR_CATEGORIES.SERVER_ERROR;
  if (input.name === 'AbortError' || text.includes('timeout')) return ERROR_CATEGORIES.NETWORK_TIMEOUT;
  if (text.includes('dns') || text.includes('name not resolved') || text.includes('enotfound')) return ERROR_CATEGORIES.DNS_FAILURE;
  if (status === 403) return ERROR_CATEGORIES.ACCESS_DENIED;
  return ERROR_CATEGORIES.UNKNOWN;
}

export function stateForCategory(category) {
  if (category === ERROR_CATEGORIES.RATE_LIMITED) return JOB_STATES.RATE_LIMITED;
  if (category === ERROR_CATEGORIES.ACCESS_DENIED || category === ERROR_CATEGORIES.WAF_CHALLENGE || category === ERROR_CATEGORIES.AUTH_EXPIRED) return JOB_STATES.ACCESS_DENIED;
  if (TRANSIENT_CATEGORIES.has(category)) return JOB_STATES.RETRY_WAIT;
  if (category === ERROR_CATEGORIES.CIRCUIT_OPEN) return JOB_STATES.RETRY_WAIT;
  return JOB_STATES.FAILED;
}

export function backoffMs(retryCount, { baseMs = 15000, maxMs = 30 * 60 * 1000, jitter = 0.2 } = {}) {
  const exponential = Math.min(maxMs, baseMs * (2 ** Math.max(0, Number(retryCount) || 0)));
  const spread = exponential * jitter;
  return Math.max(0, Math.round(exponential - spread + Math.random() * spread * 2));
}

export function retryAfterMs(headers, fallbackMs = 60000) {
  const raw = headers?.get?.('Retry-After') || headers?.['Retry-After'] || headers?.['retry-after'];
  if (!raw) return fallbackMs;
  const seconds = Number(raw);
  if (Number.isFinite(seconds)) return Math.max(0, seconds * 1000);
  const timestamp = Date.parse(raw);
  return Number.isNaN(timestamp) ? fallbackMs : Math.max(0, timestamp - Date.now());
}

function stableStringify(value) {
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(',')}]`;
  if (value && typeof value === 'object') return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(',')}}`;
  return JSON.stringify(value);
}

export function fingerprintSnapshot(payload) {
  const seats = (payload?.seats || []).map((seat) => ({
    seat_id: seat.seat_id,
    label: seat.label,
    seat_type: seat.seat_type,
    status: seat.status,
    price: seat.price,
  })).sort((a, b) => String(a.seat_id).localeCompare(String(b.seat_id)));
  const source = stableStringify({ cinema_id: payload?.cinema_id, session_id: payload?.session_id, show_date: payload?.show_date, seats });
  let hash = 2166136261;
  for (let index = 0; index < source.length; index += 1) {
    hash ^= source.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return `fnv1a-${(hash >>> 0).toString(16).padStart(8, '0')}`;
}

export function validateSeatCapture(payload) {
  const errors = [];
  for (const field of ['cinema_id', 'session_id', 'show_date']) if (!payload?.[field]) errors.push(`missing_${field}`);
  if (!Array.isArray(payload?.seats) || payload.seats.length === 0) errors.push('missing_seats');
  for (const [index, seat] of (payload?.seats || []).entries()) {
    if (!seat?.label) errors.push(`seat_${index}_missing_label`);
    if (!seat?.status) errors.push(`seat_${index}_missing_status`);
  }
  return { valid: errors.length === 0, errors };
}

export function createJob(item, previous = {}) {
  const now = new Date().toISOString();
  return {
    id: item.key,
    cinemaId: item.cinemaId,
    cinemaName: item.cinemaName || item.cinemaId,
    auditoriumId: item.roomName || null,
    sessionId: item.sessionId || null,
    showDate: item.showDate || null,
    url: item.url,
    state: previous.state || JOB_STATES.PENDING,
    lastExecutionAt: previous.lastExecutionAt || null,
    retryCount: Number(previous.retryCount || 0),
    errorCategory: previous.errorCategory || null,
    nextScheduledAt: previous.nextScheduledAt || now,
    dataFingerprint: previous.dataFingerprint || null,
    updatedAt: now,
  };
}

export function mergeJobs(items, previousJobs = {}) {
  const jobs = {};
  for (const item of items) jobs[item.key] = createJob(item, previousJobs[item.key]);
  return jobs;
}

export function updateJob(job, patch) {
  return { ...job, ...patch, updatedAt: new Date().toISOString() };
}

export function isCircuitOpen(scheduler, endpoint = 'cgv-seatmap') {
  return Number(scheduler?.circuits?.[endpoint]?.openUntil || 0) > Date.now();
}

export function recordRequest(scheduler, record, { circuitThreshold = 3, circuitMs = 15 * 60 * 1000 } = {}) {
  const endpoint = record.endpoint || 'unknown';
  const current = scheduler.circuits?.[endpoint] || { failures: 0, openUntil: 0 };
  const category = record.errorCategory;
  const failure = Boolean(category && category !== 'NONE');
  const durationMs = Number(record.durationMs || 0);
  const next = {
    ...scheduler,
    totalRequests: (scheduler.totalRequests || 0) + 1,
    successfulRequests: (scheduler.successfulRequests || 0) + (failure ? 0 : 1),
    totalLatencyMs: (scheduler.totalLatencyMs || 0) + durationMs,
    lastRequestAt: record.timestamp || new Date().toISOString(),
    errors: scheduler.errors || {},
    statusCounts: scheduler.statusCounts || {},
  };
  const statusKey = String(record.status ?? '0');
  next.statusCounts[statusKey] = (next.statusCounts[statusKey] || 0) + 1;
  next.errors[category || 'NONE'] = (next.errors[category || 'NONE'] || 0) + 1;
  next.circuits = { ...(scheduler.circuits || {}) };
  next.circuits[endpoint] = failure
    ? { failures: current.failures + 1, openUntil: current.failures + 1 >= circuitThreshold ? Date.now() + circuitMs : current.openUntil }
    : { failures: 0, openUntil: 0 };
  next.lastRecord = { ...record, responseSize: Number(record.responseSize || 0), durationMs };
  return next;
}

export function dashboardMetrics(state = {}) {
  const jobs = Object.values(state.jobs || {});
  const count = (predicate) => jobs.filter(predicate).length;
  const completed = count((job) => job.state === JOB_STATES.COMPLETED);
  const cinemas = new Set(jobs.map((job) => job.cinemaId).filter(Boolean));
  const auditoriums = new Set(jobs.map((job) => `${job.cinemaId}|${job.auditoriumId}`).filter((key) => key !== '|'));
  return {
    totalCinemas: cinemas.size,
    totalAuditoriums: auditoriums.size,
    totalJobs: jobs.length,
    completed,
    completedSeatMaps: completed,
    pending: count((job) => job.state === JOB_STATES.PENDING),
    running: count((job) => job.state === JOB_STATES.RUNNING),
    retryWait: count((job) => job.state === JOB_STATES.RETRY_WAIT),
    rateLimited: count((job) => job.state === JOB_STATES.RATE_LIMITED),
    accessDenied: count((job) => job.state === JOB_STATES.ACCESS_DENIED),
    failed: count((job) => job.state === JOB_STATES.FAILED),
    freshness: state.lastSuccessfulCollection || null,
    scheduler: state.scheduler || {},
    averageLatencyMs: state.scheduler?.totalRequests
      ? Math.round((state.scheduler.totalLatencyMs || 0) / state.scheduler.totalRequests)
      : 0,
    currentDelayMultiplier: state.scheduler?.adaptive?.delayMultiplier || 1,
    completionPercent: jobs.length ? Math.round((completed / jobs.length) * 100) : 0,
  };
}

