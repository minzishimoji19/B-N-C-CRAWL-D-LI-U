import { analyzeInput, runFixtures } from './normalizationLab.js';
import { dashboardMetrics } from './collectionEngine.js';

const status = document.querySelector('#status');
const start = document.querySelector('#start');
const stop = document.querySelector('#stop');
const auto = document.querySelector('#auto');
const successList = document.querySelector('#success-list');
const labInput = document.querySelector('#lab-input');
const labContentType = document.querySelector('#lab-content-type');
const labResults = document.querySelector('#lab-results');
const labHistory = document.querySelector('#lab-history');
const dashboardMetricsElement = document.querySelector('#dashboard-metrics');
const dashboardErrors = document.querySelector('#dashboard-errors');
let lastLabReport = null;

const render = (state) => {
  const current = state.current ? `\nĐang xử lý: ${state.current.cinemaId} / ${state.current.roomName}` : '';
  status.textContent = `${state.running ? 'Đang chạy' : 'Đã dừng'}\n${state.completed}/${state.total} thành công, ${state.skipped || 0} không có seatmap, ${state.failed} lỗi${current}${state.lastError ? `\n${state.lastError}` : ''}`;
  const successes = Object.values(state.cinemaStats || {})
    .filter((item) => item.successCount > 0)
    .sort((a, b) => String(b.lastSuccessAt || '').localeCompare(String(a.lastSuccessAt || '')));
  successList.innerHTML = successes.length
    ? `<strong>Rạp crawl thành công (${successes.length})</strong>${successes.slice(0, 30).map((item) => {
      const time = item.lastSuccessAt ? new Date(item.lastSuccessAt).toLocaleTimeString() : '';
      return `<div class="success-item">✅ ${item.cinemaName}<br><small>${item.city || ''} · ${item.successCount} suất · ${time}</small></div>`;
    }).join('')}`
    : 'Chưa có rạp nào được crawl trong phiên này.';
  const metrics = dashboardMetrics(state);
  dashboardMetricsElement.innerHTML = [
    `Cinemas: ${metrics.totalCinemas} · Auditoriums: ${metrics.totalAuditoriums}`,
    `Jobs: ${metrics.totalJobs}`,
    `Completed seat maps: ${metrics.completedSeatMaps} (${metrics.completionPercent}%)`,
    `Pending: ${metrics.pending} · Running: ${metrics.running}`,
    `Retry wait: ${metrics.retryWait} · Rate limited: ${metrics.rateLimited}`,
    `Access denied: ${metrics.accessDenied} · Failed: ${metrics.failed}`,
    `Requests: ${metrics.scheduler.totalRequests || 0}`,
    `Successful requests: ${metrics.scheduler.successfulRequests || 0} · Avg latency: ${metrics.averageLatencyMs || 0} ms`,
    `Adaptive pacing: x${Number(metrics.currentDelayMultiplier || 1).toFixed(2)}`,
    `HTTP 403: ${metrics.scheduler.statusCounts?.['403'] || 0} · HTTP 429: ${metrics.scheduler.statusCounts?.['429'] || 0} · Auth: ${metrics.scheduler.errors?.AUTH_EXPIRED || 0}`,
    `Last success: ${metrics.freshness ? new Date(metrics.freshness).toLocaleString() : 'chưa có'}`,
    `Scheduler: ${metrics.scheduler.paused ? 'paused' : 'ready'}`,
  ].join('<br>');
  dashboardErrors.textContent = Object.entries(metrics.scheduler.errors || {}).map(([key, value]) => `${key}: ${value}`).join('\n') || 'Chưa có lỗi.';
};

const refresh = () => chrome.runtime.sendMessage({ type: 'get-crawl-state' }, render);
chrome.runtime.sendMessage({ type: 'get-auto-crawl' }, (value) => {
  if (chrome.runtime.lastError) return;
  auto.checked = value?.automatic !== false;
});
start.addEventListener('click', () => {
  start.disabled = true;
  chrome.runtime.sendMessage({ type: 'start-crawl' }, (state) => { render(state || {}); start.disabled = false; });
});
stop.addEventListener('click', () => chrome.runtime.sendMessage({ type: 'stop-crawl' }, render));
auto.addEventListener('change', () => chrome.runtime.sendMessage({ type: 'set-auto-crawl', enabled: auto.checked }));
document.querySelector('#pause-dashboard').addEventListener('click', () => chrome.runtime.sendMessage({ type: 'pause-crawl' }, render));
document.querySelector('#resume-dashboard').addEventListener('click', () => chrome.runtime.sendMessage({ type: 'resume-crawl' }, render));
document.querySelector('#retry-dashboard').addEventListener('click', () => chrome.runtime.sendMessage({ type: 'retry-eligible' }, render));

const downloadJson = (filename, value) => {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }));
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 0);
};
const exportState = (kind) => chrome.runtime.sendMessage({ type: 'get-crawl-state' }, (state) => {
  if (kind === 'logs') downloadJson(`cgv-collection-logs-${Date.now()}.json`, state.diagnostics || []);
  else downloadJson(`cgv-seatmap-snapshot-manifest-${Date.now()}.json`, Object.values(state.jobs || {}).map((job) => ({
    id: job.id, cinemaId: job.cinemaId, auditoriumId: job.auditoriumId, sessionId: job.sessionId,
    state: job.state, dataFingerprint: job.dataFingerprint, lastExecutionAt: job.lastExecutionAt,
  })));
});
document.querySelector('#export-logs').addEventListener('click', () => exportState('logs'));
document.querySelector('#export-snapshots').addEventListener('click', () => exportState('snapshots'));

const history = [];
const renderLabHistory = () => {
  labHistory.textContent = history.length
    ? history.map((entry) => `${entry.generatedAt} · severity=${entry.severity} · mismatches=${entry.mismatchCount} · ${entry.input}`).join('\n')
    : 'Chưa có lịch sử.';
};
const showLabReport = (report) => {
  lastLabReport = report;
  labResults.textContent = JSON.stringify(report, null, 2);
  history.unshift({
    generatedAt: report.generatedAt,
    severity: report.differential?.severity,
    mismatchCount: report.differential?.mismatchCount,
    input: report.input,
  });
  renderLabHistory();
};
document.querySelector('#lab-run').addEventListener('click', () => {
  showLabReport(analyzeInput(labInput.value, { contentType: labContentType.value }));
});
document.querySelector('#lab-fixtures').addEventListener('click', () => {
  const reports = runFixtures();
  lastLabReport = { generatedAt: new Date().toISOString(), fixtureReports: reports, productionRequestSent: false };
  labResults.textContent = JSON.stringify(lastLabReport, null, 2);
  reports.forEach(({ report }) => history.unshift({
    generatedAt: report.generatedAt,
    severity: report.differential.severity,
    mismatchCount: report.differential.mismatchCount,
    input: report.input,
  }));
  renderLabHistory();
});
document.querySelector('#lab-export').addEventListener('click', () => {
  if (!lastLabReport) return;
  const blob = new Blob([JSON.stringify(lastLabReport, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `normalization-lab-${Date.now()}.json`;
  link.click();
  URL.revokeObjectURL(url);
});
document.querySelectorAll('.tab-button').forEach((button) => {
  button.addEventListener('click', () => {
    document.querySelectorAll('.tab-button').forEach((item) => item.classList.toggle('active', item === button));
    document.querySelectorAll('.panel').forEach((panel) => panel.classList.toggle('active', panel.id === button.dataset.tab));
  });
});

refresh();
setInterval(refresh, 1000);
