import test from 'node:test';
import assert from 'node:assert/strict';
import {
  ERROR_CATEGORIES,
  JOB_STATES,
  backoffMs,
  classifyFailure,
  createJob,
  dashboardMetrics,
  fingerprintSnapshot,
  isCircuitOpen,
  mergeJobs,
  recordRequest,
  retryAfterMs,
  stateForCategory,
  validateSeatCapture,
} from '../browser-extension/collectionEngine.js';

const item = { key: '001|123|2026-12-19', cinemaId: '001', cinemaName: 'Test Cinema', roomName: 'Cinema 1', sessionId: '123', showDate: '2026-12-19', url: 'https://example.test/seat' };

test('job persistence and duplicate merge keep a stable job id', () => {
  const jobs = mergeJobs([item, item], {});
  assert.deepEqual(Object.keys(jobs), [item.key]);
  assert.equal(createJob(item, jobs[item.key]).id, item.key);
});

test('failure categories map to safe job states', () => {
  assert.equal(classifyFailure({ status: 429 }), ERROR_CATEGORIES.RATE_LIMITED);
  assert.equal(classifyFailure({ status: 403, body: 'Request Rejected support ID' }), ERROR_CATEGORIES.WAF_CHALLENGE);
  assert.equal(stateForCategory(ERROR_CATEGORIES.SERVER_ERROR), JOB_STATES.RETRY_WAIT);
  assert.equal(stateForCategory(ERROR_CATEGORIES.WAF_CHALLENGE), JOB_STATES.ACCESS_DENIED);
});

test('backoff increases and Retry-After is honored', () => {
  assert.ok(backoffMs(3, { baseMs: 100, jitter: 0 }) >= backoffMs(1, { baseMs: 100, jitter: 0 }));
  assert.equal(retryAfterMs({ get: () => '7' }), 7000);
});

test('snapshot fingerprint is stable and changes when seat data changes', () => {
  const first = { cinema_id: '001', session_id: '123', show_date: '2026-12-19', seats: [{ seat_id: 'A1', label: 'A1', status: 'AVAILABLE', price: 100 }] };
  const reordered = { ...first, seats: [...first.seats].reverse() };
  assert.equal(fingerprintSnapshot(first), fingerprintSnapshot(reordered));
  assert.notEqual(fingerprintSnapshot(first), fingerprintSnapshot({ ...first, seats: [{ ...first.seats[0], status: 'SOLD' }] }));
});

test('seat snapshot validation and dashboard metrics work', () => {
  const capture = { cinema_id: item.cinemaId, session_id: item.sessionId, show_date: item.showDate, seats: [{ label: 'A1', status: 'AVAILABLE' }] };
  assert.equal(validateSeatCapture(capture).valid, true);
  assert.equal(validateSeatCapture({ ...capture, seats: [] }).valid, false);
  const state = { jobs: { a: { state: JOB_STATES.COMPLETED }, b: { state: JOB_STATES.ACCESS_DENIED } }, scheduler: { totalRequests: 2 } };
  assert.equal(dashboardMetrics(state).completed, 1);
  assert.equal(dashboardMetrics(state).accessDenied, 1);
});

test('circuit breaker opens after repeated failures', () => {
  let scheduler = { circuits: {}, errors: {}, totalRequests: 0 };
  for (let i = 0; i < 3; i += 1) scheduler = recordRequest(scheduler, { endpoint: 'cgv', errorCategory: 'WAF_CHALLENGE' });
  assert.equal(isCircuitOpen(scheduler, 'cgv'), true);
});

