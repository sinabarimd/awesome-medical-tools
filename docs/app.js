/* ============================================================
 * Awesome Medical Tools, filter + render
 * Vanilla JS, no dependencies. Loads docs/entries.json.
 * ============================================================ */

'use strict';

const STATE = {
  entries: [],
  filtered: [],
  search: '',
  specialties: new Set(),
  tags: new Set(),
  stages: new Set(),
  minStars: 0,
  sort: 'stars',
  firstRender: true,
};

const FILTER_LABEL = {
  specialties: 'Specialty',
  tags: 'Application',
  stages: 'Stage',
};

const STAGE_ORDER = [
  'Attending',
  'Fellow',
  'Resident',
  'MD-PhD Candidate',
  'MD Student (clinical)',
  'Unknown',
];


/* ---------- bootstrap ---------- */

document.addEventListener('DOMContentLoaded', init);

async function init() {
  try {
    const response = await fetch('entries.json');
    if (!response.ok) throw new Error('Fetch failed: ' + response.status);
    const data = await response.json();
    STATE.entries = data;
    STATE.filtered = data.slice();
    buildFilterUI(data);
    updateMastheadCounts(data);
    bindEvents();
    applyFilters();
    document.getElementById('local-warning').hidden = true;
  } catch (err) {
    console.error(err);
    document.getElementById('entries-list').innerHTML = '';
    document.getElementById('local-warning').hidden = false;
    document.getElementById('status-line').textContent = 'Could not load the catalog.';
  }
}


/* ---------- filter UI construction ---------- */

function buildFilterUI(entries) {
  const counts = countAxes(entries);

  renderCheckboxList('specialty-filters', counts.specialties, 'specialties');
  renderCheckboxList('tag-filters',       counts.tags,        'tags');
  renderCheckboxList('stage-filters',     counts.stages,      'stages', STAGE_ORDER);

  document.getElementById('specialty-meta').textContent = `${counts.specialties.size}`;
  document.getElementById('tag-meta').textContent       = `${counts.tags.size}`;
  document.getElementById('stage-meta').textContent     = `${counts.stages.size}`;
}

function countAxes(entries) {
  const specialties = new Map();
  const tags = new Map();
  const stages = new Map();
  for (const e of entries) {
    for (const d of e.clinical_domains || []) specialties.set(d, (specialties.get(d) || 0) + 1);
    for (const t of e.cross_cutting    || []) tags.set(t, (tags.get(t) || 0) + 1);
    const s = e.training_stage || 'Unknown';
    stages.set(s, (stages.get(s) || 0) + 1);
  }
  return { specialties, tags, stages };
}

function renderCheckboxList(containerId, countMap, key, customOrder) {
  let entries = [...countMap.entries()];
  if (customOrder) {
    const orderIdx = new Map(customOrder.map((v, i) => [v, i]));
    entries.sort((a, b) => {
      const ai = orderIdx.has(a[0]) ? orderIdx.get(a[0]) : 999;
      const bi = orderIdx.has(b[0]) ? orderIdx.get(b[0]) : 999;
      return ai - bi;
    });
  } else {
    entries.sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }

  const el = document.getElementById(containerId);
  el.innerHTML = entries.map(([name, count]) => `
    <label class="check-item">
      <input type="checkbox" data-filter-key="${key}" value="${esc(name)}">
      <span class="check-name" title="${esc(name)}">${esc(name)}</span>
      <span class="check-count">${count}</span>
    </label>
  `).join('');
}


/* ---------- event binding ---------- */

function bindEvents() {
  // Search (debounced).
  const searchEl = document.getElementById('search');
  let searchTimer;
  searchEl.addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      STATE.search = searchEl.value.trim();
      applyFilters();
    }, 180);
  });

  // Sort.
  document.getElementById('sort').addEventListener('change', (e) => {
    STATE.sort = e.target.value;
    applyFilters();
  });

  // Min stars.
  document.getElementById('min-stars').addEventListener('change', (e) => {
    STATE.minStars = parseInt(e.target.value, 10) || 0;
    applyFilters();
  });

  // Checkbox filters (delegated).
  document.querySelectorAll('.checkbox-list').forEach((list) => {
    list.addEventListener('change', (e) => {
      const input = e.target.closest('input[type="checkbox"]');
      if (!input) return;
      const key = input.dataset.filterKey;
      const value = input.value;
      const set = STATE[key];
      if (input.checked) set.add(value);
      else set.delete(value);
      applyFilters();
    });
  });

  // Clear buttons.
  document.getElementById('clear-filters').addEventListener('click', clearAllFilters);
  document.getElementById('clear-from-empty').addEventListener('click', clearAllFilters);

  // Chips and active pills (delegated to results container).
  document.getElementById('results').addEventListener('click', (e) => {
    const pill = e.target.closest('.active-pill');
    if (pill) {
      removeActivePill(pill);
      return;
    }
    const chip = e.target.closest('.chip');
    if (chip) {
      toggleChipFilter(chip);
      return;
    }
  });
}

function clearAllFilters() {
  STATE.search = '';
  STATE.specialties.clear();
  STATE.tags.clear();
  STATE.stages.clear();
  STATE.minStars = 0;
  STATE.sort = 'stars';

  document.getElementById('search').value = '';
  document.getElementById('sort').value = 'stars';
  document.getElementById('min-stars').value = '0';
  document.querySelectorAll('.checkbox-list input[type="checkbox"]').forEach((c) => c.checked = false);

  applyFilters();
}

function toggleChipFilter(chip) {
  const key = chip.dataset.filterType;
  const value = chip.dataset.filterValue;
  if (!key || !value) return;
  const set = STATE[key];
  if (set.has(value)) {
    set.delete(value);
  } else {
    set.add(value);
  }
  // Sync corresponding checkbox.
  const cb = document.querySelector(`input[data-filter-key="${key}"][value="${cssEscape(value)}"]`);
  if (cb) cb.checked = set.has(value);
  applyFilters();
}

function removeActivePill(pill) {
  const key = pill.dataset.filterType;
  const value = pill.dataset.filterValue;
  if (key === 'search') {
    STATE.search = '';
    document.getElementById('search').value = '';
  } else if (key === 'minStars') {
    STATE.minStars = 0;
    document.getElementById('min-stars').value = '0';
  } else if (STATE[key]) {
    STATE[key].delete(value);
    const cb = document.querySelector(`input[data-filter-key="${key}"][value="${cssEscape(value)}"]`);
    if (cb) cb.checked = false;
  }
  applyFilters();
}


/* ---------- filter + sort pipeline ---------- */

function applyFilters() {
  let r = STATE.entries.slice();

  if (STATE.search) {
    const q = STATE.search.toLowerCase();
    r = r.filter((e) => {
      const hay = [
        e.repo, e.author_github, e.author_display_name,
        e.one_line_description, e.specialty,
        ...(e.clinical_domains || []),
        ...(e.cross_cutting || []),
        e.language,
      ].filter(Boolean).join(' ').toLowerCase();
      return hay.includes(q);
    });
  }

  if (STATE.specialties.size > 0) {
    r = r.filter((e) => (e.clinical_domains || []).some((d) => STATE.specialties.has(d)));
  }
  if (STATE.tags.size > 0) {
    r = r.filter((e) => (e.cross_cutting || []).some((t) => STATE.tags.has(t)));
  }
  if (STATE.stages.size > 0) {
    r = r.filter((e) => STATE.stages.has(e.training_stage || 'Unknown'));
  }
  if (STATE.minStars > 0) {
    r = r.filter((e) => (e.stars || 0) >= STATE.minStars);
  }

  switch (STATE.sort) {
    case 'stars':
      r.sort((a, b) => (b.stars || 0) - (a.stars || 0) || a.repo.localeCompare(b.repo));
      break;
    case 'recent':
      r.sort((a, b) => (b.pushed_at || '').localeCompare(a.pushed_at || '') || a.repo.localeCompare(b.repo));
      break;
    case 'alpha':
      r.sort((a, b) => a.repo.toLowerCase().localeCompare(b.repo.toLowerCase()));
      break;
    case 'author':
      r.sort((a, b) => (a.author_display_name || a.author_github || '').toLowerCase()
          .localeCompare((b.author_display_name || b.author_github || '').toLowerCase()));
      break;
  }

  STATE.filtered = r;
  renderEntries(r);
  renderActivePills();
  updateStatusLine(r);
}


/* ---------- rendering ---------- */

function renderEntries(entries) {
  const list = document.getElementById('entries-list');
  const empty = document.getElementById('empty-state');

  if (entries.length === 0) {
    list.innerHTML = '';
    list.classList.remove('initial-load');
    empty.hidden = false;
    return;
  }
  empty.hidden = true;

  const html = entries.map((e, i) => entryHTML(e, i)).join('');
  list.innerHTML = html;

  if (STATE.firstRender) {
    list.classList.add('initial-load');
    // Apply staggered animation-delay, capped.
    const items = list.querySelectorAll('.entry');
    items.forEach((it, i) => {
      const delay = Math.min(i * 28, 560);
      it.style.animationDelay = delay + 'ms';
    });
    STATE.firstRender = false;
  } else {
    list.classList.remove('initial-load');
  }
}

function entryHTML(e, idx) {
  const repo = e.repo || '';
  const [owner, name] = repo.split('/');
  const stars = e.stars || 0;
  const lang = e.language;
  const date = formatDate(e.pushed_at);

  const allSpecialties = e.clinical_domains || [];
  const allTags = e.cross_cutting || [];

  const specialtyChips = allSpecialties.map((s) =>
    chipHTML(s, 'specialties', STATE.specialties.has(s))
  ).join('');
  const tagChips = allTags.map((t) =>
    chipHTML(t, 'tags', STATE.tags.has(t))
  ).join('');

  const author = e.author_display_name || e.author_github;
  const stage = (e.training_stage && e.training_stage !== 'Unknown') ? e.training_stage : null;
  const specialty = e.specialty;

  // Build the "byline fact" line, e.g. "Cardiology · Fellow"
  const bylineFactParts = [specialty, stage].filter(Boolean);
  const bylineFact = bylineFactParts.length > 0
    ? `<div class="entry-byline-fact">${bylineFactParts.map(esc).join('<span class="sep">·</span>')}</div>`
    : '';

  const evidence = e.evidence_quote ? `
    <div class="provenance-section">
      <div class="provenance-label">Why this is on the list</div>
      <blockquote>${esc(e.evidence_quote)}</blockquote>
    </div>` : '';

  const credEvidence = e.credential_evidence_quote ? `
    <div class="provenance-section">
      <div class="provenance-label">Credential evidence</div>
      <blockquote>${esc(e.credential_evidence_quote)}</blockquote>
    </div>` : '';

  return `
    <li class="entry" id="entry-${idx}">
      <header class="entry-head">
        <h3 class="entry-repo">
          <a href="${esc(e.html_url || ('https://github.com/' + repo))}" target="_blank" rel="noopener">${esc(owner || '')}<span class="slash">/</span>${esc(name || '')}</a>
        </h3>
        <div class="entry-meta-right">
          <span class="entry-stars" title="${stars} stars"><span class="star-mark">★</span>${formatStars(stars)}</span>
          ${lang ? `<span class="entry-lang">${esc(lang)}</span>` : ''}
        </div>
      </header>

      <p class="entry-desc">${esc(e.one_line_description || '')}</p>

      <div class="entry-author">
        <a href="https://github.com/${esc(e.author_github)}" target="_blank" rel="noopener">${esc(author)}</a>
      </div>

      ${bylineFact}

      <div class="entry-tags">
        ${specialtyChips}
        ${tagChips}
      </div>

      <div class="entry-foot">
        <span class="entry-date">Last pushed ${date}</span>
      </div>

      ${(credEvidence || evidence) ? `
      <details class="entry-provenance">
        <summary>Provenance</summary>
        <div class="provenance-content">
          ${credEvidence}
          ${evidence}
        </div>
      </details>` : ''}
    </li>
  `;
}

function chipHTML(label, filterType, isActive) {
  const cls = 'chip' + (isActive ? ' chip-active' : '');
  return `<button type="button" class="${cls}" data-filter-type="${filterType}" data-filter-value="${esc(label)}">${esc(label)}</button>`;
}


/* ---------- top-of-page numbers ---------- */

function updateMastheadCounts(entries) {
  const counts = countAxes(entries);
  const uniqueAuthors = new Set(entries.map((e) => e.author_github));

  const cells = document.querySelectorAll('.masthead-counts .count-cell');
  cells[0].querySelector('.count-num').textContent = formatInt(entries.length);
  cells[1].querySelector('.count-num').textContent = formatInt(uniqueAuthors.size);
  cells[2].querySelector('.count-num').textContent = formatInt(counts.specialties.size);
  cells[3].querySelector('.count-num').textContent = formatInt(counts.tags.size);

  // Most-recent categorized_at, used as the masthead "Updated" date.
  let mostRecent = '';
  for (const e of entries) {
    const t = e.categorized_at || '';
    if (t > mostRecent) mostRecent = t;
  }
  if (mostRecent) {
    document.getElementById('dateline-date').textContent = 'Updated ' + formatMonthDay(mostRecent);
  }
}


/* ---------- status line + active pills ---------- */

function updateStatusLine(filtered) {
  const total = STATE.entries.length;
  const n = filtered.length;
  const domains = new Set();
  for (const e of filtered) for (const d of (e.clinical_domains || [])) domains.add(d);

  const el = document.getElementById('status-line');
  if (n === total && !hasAnyFilter()) {
    el.innerHTML = `Showing the full catalog: <strong>${formatInt(n)}</strong> tools across <strong>${formatInt(domains.size)}</strong> specialties.`;
  } else {
    el.innerHTML = `Showing <strong>${formatInt(n)}</strong> of <strong>${formatInt(total)}</strong> tools across <strong>${formatInt(domains.size)}</strong> specialties.`;
  }
}

function hasAnyFilter() {
  return STATE.search ||
    STATE.specialties.size > 0 ||
    STATE.tags.size > 0 ||
    STATE.stages.size > 0 ||
    STATE.minStars > 0;
}

function renderActivePills() {
  const el = document.getElementById('active-pills');
  const pills = [];

  if (STATE.search) {
    pills.push(pillHTML('search', '', `“${STATE.search}”`));
  }
  for (const v of STATE.specialties) pills.push(pillHTML('specialties', v, v));
  for (const v of STATE.tags)        pills.push(pillHTML('tags', v, v));
  for (const v of STATE.stages)      pills.push(pillHTML('stages', v, v));
  if (STATE.minStars > 0) {
    pills.push(pillHTML('minStars', '', `≥ ${STATE.minStars} ★`));
  }

  el.innerHTML = pills.join('');
}

function pillHTML(filterType, filterValue, label) {
  return `<button class="active-pill" type="button" data-filter-type="${filterType}" data-filter-value="${esc(filterValue)}" title="Remove this filter"><span>${esc(label)}</span><span class="pill-x" aria-hidden="true">×</span></button>`;
}


/* ---------- formatting helpers ---------- */

function formatInt(n) {
  return n.toLocaleString('en-US');
}

function formatStars(n) {
  if (n >= 10000) return (n / 1000).toFixed(0) + 'k';
  if (n >= 1000)  return (n / 1000).toFixed(1).replace('.0', '') + 'k';
  return String(n);
}

function formatDate(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (isNaN(d)) return '—';
  return d.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });
}

function formatMonthDay(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d)) return '';
  return d.toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
}

function esc(s) {
  if (s === undefined || s === null) return '';
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function cssEscape(s) {
  if (window.CSS && CSS.escape) return CSS.escape(s);
  return String(s).replace(/(["\\])/g, '\\$1');
}
