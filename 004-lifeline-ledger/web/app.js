'use strict';

(() => {
  const $ = id => document.getElementById(id);
  const rank = {Extreme: 0, Severe: 1, Moderate: 2, Minor: 3, Unknown: 4, 'No spatial match': 5};
  const state = {snapshot: null, facilities: [], filtered: [], page: 0, pageSize: 20, view: 'overview', selected: null, notes: Object.create(null), lastFocus: null};
  let map = null;
  let markers = null;
  let hazards = null;
  let selectionLayer = null;
  let noticeTimer;
  const e = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const n = value => Number(value || 0).toLocaleString();
  const text = (id, value) => { $(id).textContent = value ?? ''; };
  const fmtDate = value => {
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? new Intl.DateTimeFormat(undefined, {month:'short', day:'numeric', year:'numeric', hour:'numeric', minute:'2-digit', timeZoneName:'short'}).format(date) : 'Not available';
  };
  const safeUrl = value => {
    try { const url = new URL(value); return url.protocol === 'https:' ? url.href : null; } catch { return null; }
  };
  const link = (url, label) => safeUrl(url) ? `<a href="${e(safeUrl(url))}" target="_blank" rel="noopener noreferrer">${e(label)}</a>` : '<span>Source link unavailable</span>';
  const basisLabel = value => ({alert_polygon:'Direct alert polygon', zone_geometry:'Forecast-zone geometry', unresolved:'Unresolved geometry'}[value] || 'Unspecified match basis');
  const severityTag = severity => `<span class="tag ${Object.hasOwn(rank, severity) ? e(severity.toLowerCase().replaceAll(' ', '-')) : ''}">${e(severity)}</span>`;
  const titleCase = value => String(value || '').toLowerCase().replace(/\b\w/g, x => x.toUpperCase());
  const facilityId = facility => String(facility.id);
  const matched = facility => facility.exposures.length > 0;
  const dateAgeHours = value => (Date.now() - new Date(value).getTime()) / 3600000;
  function announce(message, error = false) {
    clearTimeout(noticeTimer);
    $('notice').hidden = false;
    $('notice').classList.toggle('error', error);
    text('notice', message);
    noticeTimer = setTimeout(() => { $('notice').hidden = true; }, 9000);
  }
  function validateSnapshot(data) {
    if (!data || data.schema_version !== 1 || !data.scope || typeof data.scope.state !== 'string') throw new Error('This file is not a supported Lifeline Ledger snapshot (schema version 1).');
    if (!['captured_public_data', 'synthetic_fixture'].includes(data.mode)) throw new Error('The snapshot must identify whether it contains captured public data or a synthetic fixture.');
    for (const key of ['facilities','alerts','sources','quality','history']) if (!Array.isArray(data[key])) throw new Error(`The snapshot is missing its ${key} array.`);
    if (data.facilities.length > 100000 || data.alerts.length > 10000) throw new Error('This snapshot is too large for the browser workspace. Export a narrower geographic scope.');
    if (!Number.isFinite(Date.parse(data.as_of)) || !Number.isFinite(Date.parse(data.generated_at))) throw new Error('The snapshot has an invalid analysis or generation timestamp.');
    if (!data.metrics || !data.changes || typeof data.run_id !== 'string') throw new Error('The snapshot is missing metrics, changes, or a run ID.');
    const seen = new Set();
    for (const facility of data.facilities) {
      if (!facility || facility.id === null || facility.id === undefined || typeof facility.name !== 'string' || !Array.isArray(facility.exposures)) throw new Error('A retailer record is missing an ID, name, or exposure list.');
      if (seen.has(String(facility.id))) throw new Error('The snapshot contains duplicate retailer IDs.');
      seen.add(String(facility.id));
      if (typeof facility.lat !== 'number' || typeof facility.lon !== 'number' || !Number.isFinite(facility.lat) || !Number.isFinite(facility.lon) || Math.abs(facility.lat) > 90 || Math.abs(facility.lon) > 180) throw new Error('A retailer record has invalid coordinates.');
      if (!Object.hasOwn(rank, facility.priority)) throw new Error('A retailer record has an unrecognized priority.');
      for (const exposure of facility.exposures) if (!exposure || typeof exposure.alert_id !== 'string' || typeof exposure.event !== 'string') throw new Error('A retailer exposure is malformed.');
    }
    for (const alert of data.alerts) if (!alert || typeof alert.id !== 'string' || typeof alert.event !== 'string') throw new Error('An alert record is malformed.');
    return data;
  }
  function notesKey() { return `lifeline-ledger:notes:v1:${state.snapshot.scope.state}:${state.snapshot.scope.county || 'statewide'}`; }
  function loadNotes() {
    state.notes = Object.create(null);
    try {
      const stored = JSON.parse(localStorage.getItem(notesKey()) || '[]');
      if (Array.isArray(stored)) for (const note of stored.slice(-5000)) {
        if (note && typeof note.facilityId === 'string' && typeof note.text === 'string' && Number.isFinite(Date.parse(note.expiresAt))) state.notes[note.facilityId] = note;
      }
    } catch { announce('Local notes could not be read. The evidence snapshot is still available.', true); }
  }
  function persistNotes() {
    try { localStorage.setItem(notesKey(), JSON.stringify(Object.values(state.notes))); return true; }
    catch { announce('Your browser could not save this note. Enable local storage or copy the note before leaving.', true); return false; }
  }
  function currentNote(id) { return state.notes[String(id)] || null; }
  function noteExpired(note) { return new Date(note.expiresAt).getTime() <= Date.now(); }
  function activateSnapshot(data) {
    validateSnapshot(data);
    closeDrawer();
    state.snapshot = data;
    state.facilities = [...data.facilities].sort((a,b) => rank[a.priority] - rank[b.priority] || a.name.localeCompare(b.name) || facilityId(a).localeCompare(facilityId(b)));
    state.page = 0;
    loadNotes();
    $('loading').hidden = true;
    $('load-error').hidden = true;
    $('dashboard').hidden = false;
    $('export-button').disabled = false;
    text('scope-label', `${titleCase(data.scope.county || 'Statewide')}${data.scope.county ? ' County' : ''}, ${data.scope.state}`);
    text('metric-exposed', n(data.metrics.exposed_retailers));
    text('metric-retailers', n(data.metrics.retailers));
    text('metric-alerts', n(data.metrics.active_alerts));
    text('metric-gaps', n(data.metrics.unresolved_alerts));
    document.querySelector('.metric-quality').classList.toggle('has-gaps', data.metrics.unresolved_alerts > 0);
    text('run-label', `Run ${data.run_id.slice(0, 16)}`);
    refreshFreshness();
    populateScopeFilters();
    renderBrief();
    renderSources();
    renderChanges();
    renderMap();
    applyFilters();
    setView(state.view);
  }
  function refreshFreshness() {
    if (!state.snapshot) return;
    const data = state.snapshot;
    const source = data.sources.find(s => s.name === 'nws_alerts');
    const time = source?.retrieved_at || data.generated_at;
    const hours = dateAgeHours(time);
    const stale = !Number.isFinite(hours) || hours > 1;
    const label = data.mode === 'synthetic_fixture' ? 'SYNTHETIC EXERCISE' : stale ? 'SAVED SNAPSHOT · REFRESH NEEDED' : 'SAVED PUBLIC-DATA SNAPSHOT';
    $('snapshot-status').innerHTML = `<span class="status-pill ${stale || data.mode === 'synthetic_fixture' ? 'stale' : ''}">${e(label)}</span><strong>Analysis: ${e(fmtDate(data.as_of))}</strong><span>${stale ? 'Not a live hazard view.' : 'Captured data; no automatic updates.'}</span>`;
  }
  function populateScopeFilters() {
    const fill = (id, values, caption) => {
      const previous = $(id).value;
      $(id).innerHTML = `<option value="all">${e(caption)}</option>` + [...new Set(values.filter(Boolean))].sort((a,b)=>a.localeCompare(b)).map(value=>`<option value="${e(value)}">${e(titleCase(value))}</option>`).join('');
      if ([...$(id).options].some(option=>option.value===previous)) $(id).value=previous;
    };
    fill('city-filter', state.facilities.map(f=>f.city), 'All cities');
    fill('type-filter', state.facilities.map(f=>f.type), 'All types');
  }
  function renderBrief() {
    const counts = new Map();
    for (const facility of state.facilities) for (const exposure of facility.exposures) {
      const key = exposure.event;
      const item = counts.get(key) || {event:key, facilities:new Set(), severity:exposure.severity || 'Unknown'};
      item.facilities.add(facilityId(facility));
      if ((rank[exposure.severity] ?? 4) < (rank[item.severity] ?? 4)) item.severity = exposure.severity;
      counts.set(key,item);
    }
    const items = [...counts.values()].sort((a,b) => (rank[a.severity] ?? 4) - (rank[b.severity] ?? 4) || b.facilities.size - a.facilities.size).slice(0,3);
    $('hazard-brief').innerHTML = items.length ? items.map(item => `<article class="hazard-item"><span class="hazard-icon" aria-hidden="true">△</span><div><h3>${e(item.event)}</h3><p>${n(item.facilities.size)} location${item.facilities.size === 1 ? '' : 's'} in a matched area</p>${severityTag(item.severity)}</div></article>`).join('') : '<p class="plain-empty">No spatial matches were produced for this snapshot. Check coverage gaps before interpreting the result.</p>';
    if (state.snapshot.metrics.unresolved_alerts) $('hazard-brief').insertAdjacentHTML('beforeend', `<p class="coverage-warning">${n(state.snapshot.metrics.unresolved_alerts)} alert${state.snapshot.metrics.unresolved_alerts === 1 ? ' has' : 's have'} unresolved geography. Some locations may be missing from the worklist.</p>`);
  }
  function applyFilters() {
    if (!state.snapshot) return;
    const query = $('search').value.trim().toLocaleLowerCase();
    const exposure = $('exposure-filter').value;
    const severity = $('severity-filter').value;
    const city = $('city-filter').value;
    const storeType = $('type-filter').value;
    state.filtered = state.facilities.filter(f => (exposure === 'all' || (exposure === 'matched' ? matched(f) : !matched(f))) && (severity === 'all' || f.priority === severity) && (city === 'all' || f.city === city) && (storeType === 'all' || f.type === storeType) && (!query || [f.name,f.address,f.city,f.zip,f.type].join(' ').toLocaleLowerCase().includes(query)));
    state.page = 0;
    renderQueue();
    renderMarkers();
  }
  function renderQueue() {
    const from = state.page * state.pageSize;
    const rows = state.filtered.slice(from, from + state.pageSize);
    $('queue-body').innerHTML = rows.map(f => {
      const note = currentNote(facilityId(f));
      const noteLabel = note ? (noteExpired(note) ? 'Note expired' : note.status || 'Note saved') : 'Not yet checked';
      const events = [...new Set(f.exposures.map(x => x.event))];
      const basis = [...new Set(f.exposures.map(x => basisLabel(x.match_basis)))];
      return `<tr><td><button class="location-button" data-facility="${e(facilityId(f))}">${e(f.name)}</button><span class="location-meta">${e(titleCase(f.city))}, ${e(f.state)} ${e(f.zip)} · ${e(f.type || 'Retailer')}</span></td><td>${severityTag(f.priority)}</td><td><span class="evidence-text">${e(events[0] || 'No spatial match')}${events.length > 1 ? ` +${events.length - 1}` : ''}</span><span class="evidence-subtext">${e(basis.join(' · ') || 'Not a statement of safety')}</span></td><td><span class="tag ${note && !noteExpired(note) ? 'local' : 'unverified'}">${e(noteLabel)}</span><span class="evidence-subtext">${note ? 'Browser-local note' : 'Operating status unverified'}</span></td><td><button class="detail-button" data-facility="${e(facilityId(f))}" aria-label="View evidence for ${e(f.name)}">Evidence</button></td></tr>`;
    }).join('');
    $('queue-empty').hidden = rows.length > 0;
    text('record-count', `${n(state.filtered.length)} shown by filters`);
    text('page-summary', state.filtered.length ? `${n(from + 1)}–${n(Math.min(from + state.pageSize, state.filtered.length))} of ${n(state.filtered.length)} locations` : '0 locations');
    $('previous-page').disabled = state.page === 0;
    $('next-page').disabled = from + state.pageSize >= state.filtered.length;
    $('export-button').disabled = state.filtered.length === 0;
  }
  function initMap() {
    if (map || !window.L) return;
    try {
      $('map-fallback').hidden = true;
      map = L.map('map', {scrollWheelZoom:false, preferCanvas:true}).setView([32.9,-116.9],9);
      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom:19, attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}).addTo(map);
      hazards = L.featureGroup().addTo(map);
      markers = L.featureGroup().addTo(map);
      selectionLayer = L.featureGroup().addTo(map);
    } catch { $('map-fallback').hidden = false; map = null; }
  }
  function renderMap() {
    initMap();
    if (!map) { $('fit-map').disabled = true; return; }
    hazards.clearLayers();
    for (const alert of state.snapshot.alerts) {
      if (!alert.geometry) continue;
      try {
        const layer = L.geoJSON(alert.geometry,{style:{color:'#bc873e',fillColor:'#d8a553',weight:1.2,fillOpacity:.13}});
        const container = document.createElement('div');
        const title = document.createElement('strong'); title.textContent = alert.event; container.appendChild(title);
        const para = document.createElement('p'); para.textContent = `${basisLabel(alert.match_basis)} · ${alert.severity || 'Unknown'}`; container.appendChild(para);
        layer.bindPopup(container); layer.addTo(hazards);
      } catch { /* Invalid geometries remain represented by the evidence list. */ }
    }
    renderMarkers();
    fitMap();
  }
  function renderMarkers() {
    if (!map || !markers) return;
    markers.clearLayers();
    // Render the complete filtered scope with a Canvas renderer, not just the table page.
    const facilities = state.filtered.length || $('exposure-filter').value !== 'all' ? state.filtered : state.facilities;
    for (const facility of facilities) {
      const isMatched = matched(facility);
      const marker = L.circleMarker([facility.lat,facility.lon],{radius:isMatched?4:3,weight:1,color:isMatched?'#fff':'#dce5e6',fillColor:isMatched?'#087c73':'#8ba2a9',fillOpacity:isMatched?.9:.65});
      const tooltip = document.createElement('span'); tooltip.textContent = facility.name; marker.bindTooltip(tooltip, {direction:'top'});
      marker.on('click', () => openDrawer(facilityId(facility)));
      marker.addTo(markers);
    }
  }
  function fitMap() {
    if (!map || !state.facilities.length) return;
    const points = state.facilities.map(f => [f.lat,f.lon]);
    map.fitBounds(points,{padding:[25,25],maxZoom:11});
  }
  function renderSources() {
    const display = {nws_alerts:'National Weather Service',usda_snap:'USDA SNAP retailers'};
    $('sources-list').innerHTML = state.snapshot.sources.map(source => {
      const age = dateAgeHours(source.retrieved_at);
      const stale = source.name === 'nws_alerts' ? age > 1 : age > 24*14;
      const cadence = source.name === 'nws_alerts' ? 'Alert feed captured at retrieval time. No automatic refresh in this view.' : 'Retailer registry, not live opening hours or stock information.';
      return `<article class="source-card"><div class="source-title"><h3>${e(display[source.name] || source.name)}</h3><span class="tag ${stale ? 'moderate' : 'local'}">${source.complete ? (stale ? 'Refresh needed' : 'Complete capture') : 'Incomplete'}</span></div><dl><dt>Retrieved</dt><dd>${e(fmtDate(source.retrieved_at))}</dd><dt>Source updated</dt><dd>${e(source.updated_at ? fmtDate(source.updated_at) : 'Not supplied')}</dd><dt>Records captured</dt><dd>${n(source.record_count)}</dd></dl><p class="source-cadence">${e(cadence)}</p>${link(source.url,'Open source endpoint')}<p class="hash-label">SHA-256 · captured payload</p><code>${e(source.sha256 || 'Not provided')}</code></article>`;
    }).join('');
    $('quality-list').innerHTML = state.snapshot.quality.length ? state.snapshot.quality.map(issue => `<article class="quality-item"><span class="tag moderate">${e(issue.source || 'Pipeline')}</span><div><h3>${e(String(issue.code || 'Quality issue').replaceAll('_',' '))}</h3><p>${e(issue.message)}</p></div></article>`).join('') : '<p class="plain-empty">No pipeline quality issues were reported for this capture. This does not establish completeness beyond the declared sources and scope.</p>';
  }
  function renderChanges() {
    const changes = state.snapshot.changes;
    if (!changes.previous_run_id) {
      $('change-summary').innerHTML = '';
      $('history-list').innerHTML = '<div class="empty-panel"><h2>This is the baseline snapshot.</h2><p>There is no previous successful run for this geographic scope. Capture another snapshot with the same warehouse to see additions, changes, and records no longer observed.</p></div>';
      return;
    }
    const added = Number(changes.alerts_added || 0) + Number(changes.retailers_added || 0);
    const changed = Number(changes.alerts_changed || 0) + Number(changes.retailers_changed || 0);
    const removed = Number(changes.alerts_removed || 0) + Number(changes.retailers_removed || 0);
    $('change-summary').innerHTML = `<article class="change-card"><strong>${n(added)}</strong><span>Newly observed records</span></article><article class="change-card"><strong>${n(changed)}</strong><span>Changed records</span></article><article class="change-card"><strong>${n(removed)}</strong><span>No longer observed</span></article>`;
    const history = state.snapshot.history;
    $('history-list').innerHTML = history.length ? history.slice(0,300).map(item => `<article class="history-item"><h3><span class="tag">${e(item.entity_type)}</span> ${e(item.entity_id)}</h3><details><summary>${e(item.change === 'not_observed' ? 'Not observed in this snapshot' : titleCase(item.change))} · ${(item.fields || []).length} field differences</summary>${(item.fields || []).map(field => `<div class="field-change"><strong>${e(field.field)}</strong><span>Before: ${e(typeof field.before === 'object' ? JSON.stringify(field.before,null,2) : field.before ?? '—')}</span><span>After: ${e(typeof field.after === 'object' ? JSON.stringify(field.after,null,2) : field.after ?? '—')}</span></div>`).join('')}</details></article>`).join('') + (history.length > 300 ? '<p class="plain-empty">Showing the first 300 changes. The complete history is preserved in the snapshot file and warehouse.</p>' : '') : '<div class="content-card"><p class="plain-empty">No entity content changes were reported against the previous successful snapshot.</p></div>';
  }
  function setView(view) {
    if (!['overview','sources','changes'].includes(view)) view = 'overview';
    state.view = view;
    const headings = {overview:['OPERATIONS DESK','Know where to check next.','Weather exposure, essential food locations, and the evidence behind every match.'],sources:['EVIDENCE & QUALITY','Trust starts with visibility.','Inspect source freshness, declared coverage, and the limits of every geographic match.'],changes:['SNAPSHOT CHANGES','A record of what changed.','Compare captured evidence without rewriting what was known before.']};
    document.querySelectorAll('.view-panel').forEach(panel => { panel.hidden = panel.id !== `view-${view}`; });
    document.querySelectorAll('[data-view]').forEach(button => { const selected = button.dataset.view === view; button.classList.toggle('active',selected); if(selected) button.setAttribute('aria-current','page'); else button.removeAttribute('aria-current'); });
    const [eyebrow,title,subtitle] = headings[view];
    text('page-eyebrow',eyebrow);text('page-title',title);text('page-subtitle',subtitle);
    if (view === 'overview' && map) setTimeout(() => map.invalidateSize(),0);
  }
  function openDrawer(id) {
    const facility = state.facilities.find(f => facilityId(f) === String(id));
    if (!facility) return;
    if ($('detail-drawer').hidden) state.lastFocus = document.activeElement;
    state.selected = facilityId(facility);
    renderDetail(facility);
    $('drawer-backdrop').hidden = false;
    $('detail-drawer').hidden = false;
    document.body.style.overflow = 'hidden';
    $('close-drawer').focus();
    if (map && selectionLayer) {selectionLayer.clearLayers();L.circleMarker([facility.lat,facility.lon],{radius:9,color:'#0f3840',fillColor:'#fff',fillOpacity:.5,weight:3}).addTo(selectionLayer);}
  }
  function renderDetail(facility) {
    const exposures = facility.exposures;
    const note = currentNote(facilityId(facility));
    const now = new Date();
    const localNow = new Date(now.getTime()-now.getTimezoneOffset()*60000).toISOString().slice(0,16);
    const evidence = exposures.length ? exposures.map(exposure => {
      const alert = state.snapshot.alerts.find(a => a.id === exposure.alert_id);
      return `<article class="alert-evidence">${severityTag(exposure.severity || 'Unknown')}<h4>${e(exposure.event)}</h4><p><strong>${e(basisLabel(exposure.match_basis))}</strong></p><p>${e(alert?.headline || 'No headline supplied.')}</p>${alert ? `<p>Effective ${e(fmtDate(alert.effective))}<br>Expires ${e(fmtDate(alert.expires))}</p><details><summary>Read captured alert text</summary><p>${e(alert.description || 'No description supplied.')}</p>${alert.instruction ? `<p><strong>Official instructions</strong><br>${e(alert.instruction)}</p>` : ''}</details>` : ''}${link(exposure.source_url || alert?.source_url,'Open source alert record')}</article>`;
    }).join('') : '<p>No spatial match appears in this capture. This is not evidence of safe access or uninterrupted service.</p>';
    $('detail-content').innerHTML = `<h2 id="detail-title">${e(facility.name)}</h2><p class="detail-address">${e(facility.address)}<br>${e(titleCase(facility.city))}, ${e(facility.state)} ${e(facility.zip)}</p><div class="detail-tags">${severityTag(facility.priority)}<span class="tag unverified">Operating status unverified</span></div><p class="detail-metadata">${e(facility.type || 'SNAP retailer')} · Registry ID ${e(facilityId(facility))}</p><section class="detail-section"><h3>Why this location is listed</h3><p>${exposures.length ? 'Its registered location intersects the following captured hazard geography. Verify the current situation directly.' : 'It is a retailer within the selected geographic scope.'}</p>${evidence}</section><section class="detail-section"><h3>Record a follow-up</h3><p>Notes stay in this browser only. They are not shared, independently verified, or used to change official exposure data. Include a source and avoid personal information.</p>${note ? `<div class="saved-note ${noteExpired(note) ? 'expired' : ''}"><strong>${e(note.status)}${noteExpired(note) ? ' · expired' : ''}</strong><p>${e(note.text)}</p><p><strong>Source:</strong> ${e(note.source)}</p><time>Observed ${e(fmtDate(note.observedAt))}<br>Review by ${e(fmtDate(note.expiresAt))}</time><br><button type="button" class="delete-note" id="delete-note">Delete local note</button></div>` : ''}<form id="note-form" class="note-form"><label for="note-status">Follow-up progress</label><select id="note-status"><option>Needs follow-up</option><option>Contact attempted</option><option>Evidence received</option></select><label for="note-text">What did you learn?</label><textarea id="note-text" maxlength="2000" required placeholder="Describe what was checked and what still needs verification."></textarea><label for="note-source">Evidence source</label><input id="note-source" maxlength="400" required placeholder="For example: store's official website or direct call"><div class="form-row"><div><label for="note-observed">Observed at (local time)</label><input id="note-observed" type="datetime-local" required value="${e(localNow)}"></div><div><label for="note-expiry">Review again after</label><select id="note-expiry"><option value="1">1 hour</option><option value="6" selected>6 hours</option><option value="24">24 hours</option><option value="72">72 hours</option></select></div></div><button class="button button-dark" type="submit">Save browser-local note</button><p id="note-message" class="form-message" role="status"></p></form></section>`;
    if (note) {
      $('note-status').value = note.status;
      $('note-text').value = note.text;
      $('note-source').value = note.source;
      $('delete-note').addEventListener('click',() => {
        const old = state.notes[facilityId(facility)]; delete state.notes[facilityId(facility)];
        if (!persistNotes()) { state.notes[facilityId(facility)] = old; return; }
        renderDetail(facility);renderQueue();
      });
    }
    $('note-form').addEventListener('submit', event => {
      event.preventDefault();
      const observed = new Date($('note-observed').value);
      const content = $('note-text').value.trim();
      const source = $('note-source').value.trim();
      if (!content || !source || !Number.isFinite(observed.getTime()) || observed.getTime()>Date.now()+300000) { text('note-message','Enter a note, evidence source, and valid observation time that is not in the future.'); return; }
      const id = facilityId(facility);const previous = state.notes[id];
      state.notes[id] = {facilityId:id,status:$('note-status').value,text:content,source,observedAt:observed.toISOString(),recordedAt:new Date().toISOString(),expiresAt:new Date(observed.getTime()+Number($('note-expiry').value)*3600000).toISOString(),snapshotRunId:state.snapshot.run_id};
      if (!persistNotes()) {if(previous) state.notes[id]=previous;else delete state.notes[id];text('note-message','The note could not be saved. Copy it before closing.');return;}
      renderDetail(facility);renderQueue();text('note-message','Saved on this browser. The official operating status remains unverified.');
    });
  }
  function closeDrawer() {
    if ($('detail-drawer').hidden) return;
    $('detail-drawer').hidden = true;
    $('drawer-backdrop').hidden = true;
    document.body.style.overflow = '';
    if (selectionLayer) selectionLayer.clearLayers();
    state.selected = null;
    if (state.lastFocus && typeof state.lastFocus.focus === 'function') state.lastFocus.focus();
  }
  function csvCell(value) {
    let str = String(value ?? '');
    if (/^[\s]*[=+\-@]/.test(str) || /^[\t\r\n]/.test(str)) str = `'${str}`;
    return `"${str.replaceAll('"','""')}"`;
  }
  function exportQueue() {
    if (!state.snapshot || !state.filtered.length) return;
    const header = ['retailer_id','name','address','city','state','zip','store_type','highest_severity','exposure_events','match_basis','operating_status','source_alert_urls','snapshot_as_of','run_id','local_follow_up','local_note','evidence_source','note_observed_at','note_review_by','note_expired'];
    const rows = state.filtered.map(f => {
      const note = currentNote(facilityId(f));
      return [facilityId(f),f.name,f.address,f.city,f.state,f.zip,f.type,f.priority,[...new Set(f.exposures.map(x=>x.event))].join(' | '),[...new Set(f.exposures.map(x=>basisLabel(x.match_basis)))].join(' | '),'Unverified',[...new Set(f.exposures.map(x=>safeUrl(x.source_url)).filter(Boolean))].join(' | '),state.snapshot.as_of,state.snapshot.run_id,note?.status || '',note?.text || '',note?.source || '',note?.observedAt || '',note?.expiresAt || '',note ? String(noteExpired(note)) : ''];
    });
    const content = '\uFEFF'+[header,...rows].map(row=>row.map(csvCell).join(',')).join('\r\n');
    const blob = new Blob([content],{type:'text/csv;charset=utf-8'});
    const url = URL.createObjectURL(blob);const anchor=document.createElement('a');
    anchor.href=url;anchor.download=`lifeline-worklist-${state.snapshot.scope.state}-${state.snapshot.as_of.slice(0,10)}.csv`;anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    announce(`Exported ${n(rows.length)} filtered locations with source links and snapshot timestamps. Local notes are included when present.`);
  }
  document.querySelectorAll('[data-view]').forEach(button=>button.addEventListener('click',()=>setView(button.dataset.view)));
  $('search').addEventListener('input',applyFilters);$('exposure-filter').addEventListener('change',applyFilters);$('severity-filter').addEventListener('change',applyFilters);$('city-filter').addEventListener('change',applyFilters);$('type-filter').addEventListener('change',applyFilters);
  $('queue-body').addEventListener('click',event=>{const button=event.target.closest('[data-facility]');if(button)openDrawer(button.dataset.facility);});
  $('previous-page').addEventListener('click',()=>{state.page=Math.max(0,state.page-1);renderQueue();});
  $('next-page').addEventListener('click',()=>{state.page++;renderQueue();});
  $('export-button').addEventListener('click',exportQueue);$('fit-map').addEventListener('click',fitMap);
  $('close-drawer').addEventListener('click',closeDrawer);$('drawer-backdrop').addEventListener('click',closeDrawer);
  document.addEventListener('keydown',event=>{
    if($('detail-drawer').hidden)return;
    if(event.key==='Escape'){closeDrawer();return;}
    if(event.key==='Tab'){
      const elements=[...$('detail-drawer').querySelectorAll('button,a[href],input,select,textarea,[tabindex="0"]')].filter(el=>!el.disabled&&el.getClientRects().length);
      const first=elements[0],last=elements[elements.length-1];
      if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus();}
      else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus();}
    }
  });
  $('snapshot-file').addEventListener('change',async event=>{
    const file=event.target.files?.[0];if(!file)return;
    try {if(file.size>50*1024*1024)throw new Error('Choose a snapshot smaller than 50 MB.');const data=JSON.parse(await file.text());activateSnapshot(data);announce(`Loaded ${file.name}. This file stays in your browser.`);}
    catch(error){announce(`Snapshot not loaded: ${error.message}`,true);}
    finally{event.target.value='';}
  });
  async function start() {
    try {const response=await fetch('snapshot.json',{cache:'no-store'});if(!response.ok)throw new Error(`Snapshot request returned HTTP ${response.status}.`);activateSnapshot(await response.json());}
    catch(error){$('loading').hidden=true;$('load-error').hidden=false;text('load-error-message',`The bundled snapshot could not be opened. Serve this folder over HTTP, or choose a generated snapshot JSON file. ${error.message}`);}
  }
  setInterval(()=>{refreshFreshness();if(state.snapshot)renderQueue();},60000);
  start();
})();
