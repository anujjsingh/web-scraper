/* ── State ───────────────────────────────────────────────────────────────── */
let activeJobId   = null;
let selectedJobId = null;
let pollTimer     = null;

/* ── DOM refs ────────────────────────────────────────────────────────────── */
const $ = id => document.getElementById(id);
const scrapeForm       = $('scrapeForm');
const urlInput         = $('urlInput');
const maxPagesInput    = $('maxPages');
const waitMsInput      = $('waitMs');
const scrapeBtn        = $('scrapeBtn');
const activeSection    = $('activeJobSection');
const jobDot           = $('jobDot');
const jobStatusText    = $('jobStatusText');
const jobUrlEl         = $('jobUrl');
const progressBar      = $('progressBar');
const jobPages         = $('jobPages');
const jobRows          = $('jobRows');
const cancelJobBtn     = $('cancelJobBtn');
const resultsSection   = $('resultsSection');
const resultsJobUrl    = $('resultsJobUrl');
const resultsCount     = $('resultsCount');
const downloadCsvBtn   = $('downloadCsvBtn');
const resultsHead      = $('resultsHead');
const resultsBody      = $('resultsBody');
const resultsEmpty     = $('resultsEmpty');
const resultsTableWrap = $('resultsTableWrap');
const historyList      = $('historyList');
const filterFrom       = $('filterFrom');
const filterTo         = $('filterTo');
const filterBtn        = $('filterBtn');
const clearFilterBtn   = $('clearFilterBtn');
const themeToggle      = $('themeToggle');

/* ── Theme ───────────────────────────────────────────────────────────────── */
const savedTheme = localStorage.getItem('theme') || 'light';
document.documentElement.setAttribute('data-theme', savedTheme);

themeToggle.addEventListener('click', () => {
  const next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  localStorage.setItem('theme', next);
});

/* ── Scrape form submit ───────────────────────────────────────────────────── */
scrapeForm.addEventListener('submit', async e => {
  e.preventDefault();
  const url = urlInput.value.trim();
  if (!url) return;

  scrapeBtn.disabled = true;
  scrapeBtn.textContent = 'Starting…';

  try {
    const res = await api('POST', '/api/scrape', {
      url,
      max_pages: parseInt(maxPagesInput.value) || 20,
      wait_ms:   parseInt(waitMsInput.value)   || 2000,
    });
    activeJobId = res.job_id;
    startPolling(activeJobId);
    showActiveJob(url, 'running');
    loadHistory();
  } catch (err) {
    alert('Error: ' + err.message);
  } finally {
    scrapeBtn.disabled = false;
    scrapeBtn.innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="5 12 12 5 19 12"/><polyline points="12 19 12 5"/></svg>Scrape`;
  }
});

/* ── Job polling ─────────────────────────────────────────────────────────── */
function startPolling(jobId) {
  clearInterval(pollTimer);
  pollTimer = setInterval(() => pollJob(jobId), 2000);
}

async function pollJob(jobId) {
  try {
    const job = await api('GET', `/api/jobs/${jobId}`);
    updateActiveJobUI(job);

    if (job.status === 'completed' || job.status === 'failed') {
      clearInterval(pollTimer);
      pollTimer = null;
      loadHistory();
      if (job.status === 'completed') {
        selectedJobId = jobId;
        await loadResults(jobId, job.url);
        markSelectedHistory(jobId);
      }
    }
  } catch (err) {
    clearInterval(pollTimer);
  }
}

function updateActiveJobUI(job) {
  jobDot.className = 'job-status-dot ' + job.status;
  jobStatusText.textContent =
    job.status === 'running'   ? 'Running…' :
    job.status === 'completed' ? 'Completed' :
    job.status === 'failed'    ? 'Failed' :
    'Pending…';
  jobUrlEl.textContent = job.url;
  jobPages.textContent = `Pages: ${job.pages_done}`;
  jobRows.textContent  = `Rows: ${job.rows_found}`;

  const pct = job.status === 'completed' ? 100 :
              job.pages_done > 0 ? Math.min(95, (job.pages_done / (job.pages_done + 1)) * 100) : 10;
  progressBar.style.width = pct + '%';

  if (job.error_msg) {
    jobStatusText.textContent = 'Failed: ' + job.error_msg.substring(0, 80);
  }
}

function showActiveJob(url, status) {
  activeSection.classList.remove('hidden');
  jobDot.className = 'job-status-dot running';
  jobStatusText.textContent = 'Starting…';
  jobUrlEl.textContent = url;
  progressBar.style.width = '5%';
  jobPages.textContent = 'Pages: 0';
  jobRows.textContent  = 'Rows: 0';
}

cancelJobBtn.addEventListener('click', async () => {
  if (!activeJobId) return;
  if (!confirm('Cancel and delete this job?')) return;
  clearInterval(pollTimer);
  try {
    await api('DELETE', `/api/jobs/${activeJobId}`);
  } catch (_) {}
  activeJobId = null;
  activeSection.classList.add('hidden');
  loadHistory();
});

/* ── Results ─────────────────────────────────────────────────────────────── */
async function loadResults(jobId, url) {
  resultsSection.classList.remove('hidden');
  resultsJobUrl.textContent = url || '';
  resultsHead.innerHTML = '';
  resultsBody.innerHTML = '<tr><td colspan="99" style="text-align:center;padding:24px;color:var(--text-2)">Loading…</td></tr>';
  resultsTableWrap.classList.remove('hidden');
  resultsEmpty.classList.add('hidden');

  try {
    const rows = await api('GET', `/api/jobs/${jobId}/results`);
    renderTable(rows);
    resultsCount.textContent = rows.length + ' rows';
    downloadCsvBtn.onclick = () => window.open(`/api/jobs/${jobId}/csv`, '_blank');
  } catch (err) {
    resultsBody.innerHTML = '';
    resultsEmpty.classList.remove('hidden');
  }
}

function renderTable(rows) {
  if (!rows.length) {
    resultsTableWrap.classList.add('hidden');
    resultsEmpty.classList.remove('hidden');
    return;
  }

  // Collect all column keys in order
  const keySeen = new Set();
  const keys = [];
  for (const r of rows) {
    for (const k of Object.keys(r.data)) {
      if (!keySeen.has(k)) { keySeen.add(k); keys.push(k); }
    }
  }

  // Header
  const headRow = document.createElement('tr');
  ['Page', 'Row', ...keys].forEach(k => {
    const th = document.createElement('th');
    th.textContent = k;
    headRow.appendChild(th);
  });
  resultsHead.innerHTML = '';
  resultsHead.appendChild(headRow);

  // Body (cap at 500 rows for perf)
  resultsBody.innerHTML = '';
  const displayRows = rows.slice(0, 500);
  for (const r of displayRows) {
    const tr = document.createElement('tr');
    [r.page_num, r.row_index, ...keys.map(k => r.data[k] ?? '')].forEach(val => {
      const td = document.createElement('td');
      td.textContent = val ?? '';
      td.title = val ?? '';
      tr.appendChild(td);
    });
    resultsBody.appendChild(tr);
  }

  if (rows.length > 500) {
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.colSpan = keys.length + 2;
    td.style.cssText = 'text-align:center;color:var(--text-2);font-size:.8rem;padding:10px';
    td.textContent = `Showing 500 of ${rows.length} rows. Download CSV for all data.`;
    tr.appendChild(td);
    resultsBody.appendChild(tr);
  }
}

/* ── History ─────────────────────────────────────────────────────────────── */
async function loadHistory() {
  const params = new URLSearchParams();
  if (filterFrom.value) params.set('start_date', filterFrom.value);
  if (filterTo.value)   params.set('end_date',   filterTo.value);
  const qs = params.toString() ? '?' + params.toString() : '';

  try {
    const jobs = await api('GET', '/api/jobs' + qs);
    renderHistory(jobs);
  } catch (_) {}
}

function renderHistory(jobs) {
  if (!jobs.length) {
    historyList.innerHTML = '<div class="empty-state">No scrapes match the filter.</div>';
    return;
  }
  historyList.innerHTML = '';
  for (const job of jobs) {
    const item = document.createElement('div');
    item.className = 'history-item' + (job.id === selectedJobId ? ' selected' : '');
    item.dataset.id = job.id;

    const created = new Date(job.created_at + 'Z').toLocaleString();
    const duration = job.completed_at
      ? Math.round((new Date(job.completed_at + 'Z') - new Date(job.created_at + 'Z')) / 1000) + 's'
      : '—';

    item.innerHTML = `
      <div class="history-item-left">
        <div class="history-item-url" title="${escHtml(job.url)}">${escHtml(job.url)}</div>
        <div class="history-item-meta">
          <span>${created}</span>
          <span>${job.rows_found} rows</span>
          <span>${job.pages_done} pages</span>
          <span>${duration}</span>
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-shrink:0">
        <span class="status-pill ${job.status}">${job.status}</span>
        <button class="btn-delete" data-id="${job.id}" title="Delete">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
            <polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>
            <path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4h6v2"/>
          </svg>
        </button>
      </div>
    `;

    // Click to load results
    item.addEventListener('click', async e => {
      if (e.target.closest('.btn-delete')) return;
      selectedJobId = job.id;
      markSelectedHistory(job.id);
      await loadResults(job.id, job.url);
    });

    // Delete button
    item.querySelector('.btn-delete').addEventListener('click', async e => {
      e.stopPropagation();
      if (!confirm('Delete this job and its results?')) return;
      try {
        await api('DELETE', `/api/jobs/${job.id}`);
        if (job.id === selectedJobId) {
          selectedJobId = null;
          resultsSection.classList.add('hidden');
        }
        if (job.id === activeJobId) {
          clearInterval(pollTimer);
          activeJobId = null;
          activeSection.classList.add('hidden');
        }
        loadHistory();
      } catch (err) { alert('Delete failed: ' + err.message); }
    });

    historyList.appendChild(item);
  }
}

function markSelectedHistory(jobId) {
  document.querySelectorAll('.history-item').forEach(el => {
    el.classList.toggle('selected', el.dataset.id === jobId);
  });
}

filterBtn.addEventListener('click', loadHistory);
clearFilterBtn.addEventListener('click', () => {
  filterFrom.value = '';
  filterTo.value   = '';
  loadHistory();
});

/* ── API helper ──────────────────────────────────────────────────────────── */
async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || res.statusText);
  }
  return res.json();
}

function escHtml(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

/* ── Init ────────────────────────────────────────────────────────────────── */
loadHistory();
