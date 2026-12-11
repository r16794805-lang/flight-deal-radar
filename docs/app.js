{
'use strict';
/* ---------- Grundlagen ---------- */
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const eur = v => Math.round(v).toLocaleString('de-DE') + ' €';
const dfmt = s => s ? new Date(s.length === 10 ? s + 'T12:00:00' : s).toLocaleDateString('de-DE', {weekday:'short', day:'2-digit', month:'2-digit', year:'2-digit'}) : '–';
const dtfmt = s => s ? new Date(s).toLocaleString('de-DE', {weekday:'short', day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit'}) + ' Uhr' : '–';
const hm = m => m ? `${Math.floor(m/60)} h ${String(m%60).padStart(2,'0')} min` : '–';
const b64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
const tob64 = u => btoa(String.fromCharCode(...new Uint8Array(u)));
const store = {get(k){try{return localStorage.getItem(k) ?? sessionStorage.getItem(k)}catch{return null}},
  set(k,v,persist){try{(persist?localStorage:sessionStorage).setItem(k,v)}catch{}},
  del(k){try{localStorage.removeItem(k);sessionStorage.removeItem(k)}catch{}}};
function toast(t, ms=4000){const el=$('#toast');el.textContent=t;el.hidden=false;clearTimeout(toast.t);toast.t=setTimeout(()=>el.hidden=true,ms)}

const AIRLINES = {TK:'Turkish Airlines',QR:'Qatar Airways',EK:'Emirates',EY:'Etihad',VN:'Vietnam Airlines',TG:'Thai Airways',SQ:'Singapore Airlines',
  PR:'Philippine Airlines','5J':'Cebu Pacific',MH:'Malaysia Airlines',LH:'Lufthansa',OS:'Austrian',LX:'Swiss',CX:'Cathay Pacific',CZ:'China Southern',
  MU:'China Eastern',CA:'Air China',HU:'Hainan Airlines',AI:'Air India',WY:'Oman Air',GF:'Gulf Air',KU:'Kuwait Airways',SV:'Saudia',MS:'EgyptAir',
  PC:'Pegasus',FZ:'flydubai',G9:'Air Arabia',W6:'Wizz Air',FR:'Ryanair',U2:'easyJet',KL:'KLM',AF:'Air France',BA:'British Airways',AY:'Finnair',
  LO:'LOT',BR:'EVA Air',CI:'China Airlines',D7:'AirAsia X',AK:'AirAsia',FD:'Thai AirAsia',TR:'Scoot',VJ:'VietJet',J9:'Jazeera',UL:'SriLankan',
  ET:'Ethiopian',KE:'Korean Air',OZ:'Asiana',JL:'JAL',NH:'ANA',XY:'flynas',GA:'Garuda',JQ:'Jetstar',DE:'Condor',EW:'Eurowings',XQ:'SunExpress',
  '3U':'Sichuan Airlines',MF:'Xiamen Air',HO:'Juneyao',ZH:'Shenzhen Airlines',VS:'Virgin Atlantic',IB:'Iberia',AZ:'ITA Airways',SN:'Brussels',OK:'Czech Airlines',QF:'Qantas',PG:'Bangkok Airways',QH:'Bamboo Airways',OD:'Batik Air',ID:'Batik Air',Z2:'AirAsia Philippines'};
const airline = c => AIRLINES[c] || c;
const KIND = {roundtrip:'Hin & Rück', openjaw:'Open Jaw / 2 Einzelflüge', separate:'Getrennte Tickets'};

/* ---------- Repository / Zugang ---------- */
const repo = (() => {
  const o = store.get('radar_repo');
  if (o) return o;
  const h = location.hostname, p = location.pathname.split('/').filter(Boolean);
  if (h.endsWith('.github.io')) return h.split('.')[0] + '/' + (p[0] || h);
  return '';
})();
const S = {key:null, token:null, data:null, settings:null, meta:null, kind:'all', dest:'', sort:'price', shown:30, poll:null, runActive:false};

/* ---------- Krypto (passend zu radar/crypto.py) ---------- */
async function deriveKey(pw, meta){
  const base = await crypto.subtle.importKey('raw', new TextEncoder().encode(pw), 'PBKDF2', false, ['deriveKey']);
  return crypto.subtle.deriveKey({name:'PBKDF2', salt:b64(meta.salt), iterations:meta.iterations || 310000, hash:'SHA-256'},
    base, {name:'AES-GCM', length:256}, true, ['encrypt','decrypt']);
}
async function decrypt(box){
  const pt = await crypto.subtle.decrypt({name:'AES-GCM', iv:b64(box.iv)}, S.key, b64(box.ct));
  return JSON.parse(new TextDecoder().decode(pt));
}
async function encrypt(obj){
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt({name:'AES-GCM', iv}, S.key, new TextEncoder().encode(JSON.stringify(obj)));
  return {v:1, iv:tob64(iv), ct:tob64(ct)};
}

/* ---------- Daten laden ---------- */
async function gh(path, opt={}){
  const r = await fetch('https://api.github.com/repos/' + repo + path, {...opt, headers:{
    'Accept':'application/vnd.github+json', ...(S.token ? {'Authorization':'Bearer ' + S.token} : {}), ...(opt.headers || {})}});
  if (!r.ok && r.status !== 204) throw new Error('GitHub ' + r.status + ': ' + (await r.text()).slice(0,160));
  return r.status === 204 ? null : r.json();
}
async function loadFile(name){
  if (S.token && repo){
    try{
      const r = await fetch(`https://api.github.com/repos/${repo}/contents/docs/data/${name}?ref=main&t=${Date.now()}`,
        {headers:{'Accept':'application/vnd.github.raw+json','Authorization':'Bearer ' + S.token}});
      if (r.ok) return r.json();
      if (r.status === 404) return null;
    }catch{}
  }
  const r = await fetch('data/' + name + '?t=' + Date.now(), {cache:'no-store'});
  if (!r.ok) return null;
  return r.json();
}

/* ---------- Anmeldung ---------- */
async function unlockWith(key, remember){
  S.key = key;
  const chk = await loadFile('check.enc');
  if (chk) await decrypt(chk); // wirft bei falschem Passwort
  const raw = tob64(await crypto.subtle.exportKey('raw', key));
  store.del('radar_key'); store.set('radar_key', raw, remember);
  const acc = await loadFile('access.enc').catch(() => null);
  if (acc){ try{ S.token = (await decrypt(acc)).token; }catch{} }
  $('#login').hidden = true; $('#app').hidden = false;
  await reload();
  watchRuns();
}
async function boot(){
  S.meta = await fetch('data/meta.json?t=' + Date.now(), {cache:'no-store'}).then(r => r.ok ? r.json() : null).catch(() => null);
  if (!S.meta){
    $('#login').hidden = false;
    $('#loginMsg').textContent = 'Noch kein Suchlauf erfolgt: Die Daten werden beim ersten Lauf angelegt. Bitte den Workflow einmal starten.';
    $('#loginBtn').disabled = true; return;
  }
  const saved = store.get('radar_key');
  if (saved){
    try{
      const k = await crypto.subtle.importKey('raw', b64(saved), {name:'AES-GCM'}, true, ['encrypt','decrypt']);
      await unlockWith(k, !!localStorage.getItem('radar_key')); return;
    }catch{ store.del('radar_key'); }
  }
  $('#login').hidden = false; $('#pw').focus();
}
$('#loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  const btn = $('#loginBtn'); btn.disabled = true; $('#loginMsg').textContent = 'Entschlüssele …';
  try{ await unlockWith(await deriveKey($('#pw').value, S.meta), $('#remember').checked); $('#loginMsg').textContent = ''; }
  catch(err){ S.key = null; $('#loginMsg').textContent = 'Falsches Passwort oder Daten nicht lesbar.'; }
  btn.disabled = false;
});
$('#logoutBtn').addEventListener('click', () => { store.del('radar_key'); location.reload(); });

async function reload(){
  const box = await loadFile('radar.enc');
  S.data = box ? await decrypt(box) : null;
  const sb = await loadFile('settings.enc');
  S.settings = sb ? await decrypt(sb) : (S.data && S.data.settings_used) || null;
  renderAll();
}

/* ---------- Status & Suchlauf ---------- */
function setState(kind, text){
  const b = $('#stState'); b.querySelector('.dot').className = 'dot ' + kind; b.querySelector('span').textContent = text;
  document.querySelector('.top').classList.toggle('busy', kind === 'run');
}
function renderStatus(){
  const d = S.data || {};
  $('#stLast').textContent = d.last_success_at ? dtfmt(d.last_success_at) : 'noch keine';
  $('#stNext').textContent = d.next_auto_at ? dtfmt(d.next_auto_at) : '–';
  $('#stCount').textContent = (d.offers || []).length;
  if (!S.runActive){
    const lr = d.last_run;
    const map = {ok:['ok','Bereit'], partial:['ok','Teilweise erfolgreich'], error:['err','Letzter Lauf fehlgeschlagen'], no_sources:['err','Keine Quelle eingerichtet']};
    const [k, t] = lr ? (map[lr.status] || ['', lr.status]) : ['', 'Noch kein Lauf'];
    setState(k, t);
  }
  const msgs = [];
  if (d.last_run && d.last_run.status === 'no_sources') msgs.push('Es ist noch kein API-Schlüssel hinterlegt. Ohne Schlüssel werden keine Flüge gesucht und keine Preise angezeigt.');
  if (!S.token) msgs.push('„Jetzt suchen“ und das Speichern von Einstellungen brauchen einmalig einen GitHub-Zugang (Einstellungen, ganz unten).');
  $('#banner').hidden = !msgs.length; $('#banner').textContent = msgs.join(' ');
  $('#refreshBtn').disabled = !S.token;
  $('#refreshBtn').title = S.token ? 'Startet sofort einen Suchlauf auf dem Server' : 'Erst GitHub-Zugang in den Einstellungen hinterlegen';
}
async function checkRuns(){
  if (!repo) return;
  try{
    const js = await gh('/actions/workflows/search.yml/runs?per_page=5');
    const active = (js.workflow_runs || []).find(r => r.status !== 'completed');
    const was = S.runActive; S.runActive = !!active;
    if (active) setState('run', active.status === 'queued' ? 'In Warteschlange …' : 'Suche läuft …');
    if (was && !active){ toast('Suchlauf beendet, lade neue Ergebnisse …'); setTimeout(reload, 4000); }
    clearTimeout(S.poll); S.poll = setTimeout(checkRuns, active ? 10000 : 60000);
    if (!active) renderStatus();
  }catch{ clearTimeout(S.poll); S.poll = setTimeout(checkRuns, 120000); }
}
function watchRuns(){ checkRuns(); }
$('#refreshBtn').addEventListener('click', async () => {
  if (!S.token) return;
  $('#refreshBtn').disabled = true;
  try{
    await gh('/actions/workflows/search.yml/dispatches', {method:'POST', body:JSON.stringify({ref:'main'})});
    S.runActive = true; setState('run', 'Gestartet …'); toast('Suchlauf gestartet. Dauert ca. 5–10 Minuten, die Seite aktualisiert sich selbst.', 6000);
    setTimeout(checkRuns, 6000);
  }catch(e){ toast('Start fehlgeschlagen: ' + e.message, 7000); }
  setTimeout(() => $('#refreshBtn').disabled = !S.token, 15000);
});

/* ---------- Angebote ---------- */
function checkLinks(o){
  const a = o.origin, b = o.destination, d1 = o.depart_date, d2 = o.return_date, n = (S.settings && S.settings.adults) || 2;
  const yy = s => s.slice(2).replace(/-/g,'');
  if (o.kind !== 'roundtrip' || o.return_from !== b || o.return_to !== a){
    return [['Kayak', `https://www.kayak.de/flights/${a}-${b}/${d1}/${o.return_from}-${o.return_to}/${d2}/${n}adults?sort=price_a`],
            ['Momondo', `https://www.momondo.de/flight-search/${a}-${b}/${d1}/${o.return_from}-${o.return_to}/${d2}/${n}adults?sort=price_a`]];
  }
  return [
    ['Google', `https://www.google.com/travel/flights?hl=de&curr=EUR&q=${encodeURIComponent(`Flights from ${a} to ${b} on ${d1} through ${d2}`)}`],
    ['Skyscanner', `https://www.skyscanner.de/transport/fluge/${a.toLowerCase()}/${b.toLowerCase()}/${yy(d1)}/${yy(d2)}/?adultsv2=${n}&rtn=1`],
    ['Kayak', `https://www.kayak.de/flights/${a}-${b}/${d1}/${d2}/${n}adults?sort=price_a`],
    ['Momondo', `https://www.momondo.de/flight-search/${a}-${b}/${d1}/${d2}/${n}adults?sort=price_a`],
    ['Kiwi', `https://www.kiwi.com/de/search/results/${a}/${b}/${d1}/${d2}`]];
}
function ring(score){
  const c = 2 * Math.PI * 24, col = score >= 80 ? 'var(--coral)' : score >= 60 ? 'var(--mint)' : '#5b6f78';
  return `<div class="score" title="Deal-Score"><svg viewBox="0 0 58 58"><circle cx="29" cy="29" r="24" fill="none" stroke="#1c2a31" stroke-width="5"/>
    <circle cx="29" cy="29" r="24" fill="none" stroke="${col}" stroke-width="5" stroke-linecap="round" stroke-dasharray="${c*score/100} ${c}"/></svg><b>${score}</b></div>`;
}
function filtered(){
  let L = (S.data && S.data.offers) || [];
  if (S.kind === 'direct') L = L.filter(o => o.stops_out === 0 && (o.stops_back === 0 || o.stops_back == null) && o.kind === 'roundtrip');
  else if (S.kind !== 'all') L = L.filter(o => o.kind === S.kind);
  if (S.dest) L = L.filter(o => o.destination === S.dest);
  L = [...L];
  if (S.sort === 'score') L.sort((a,b) => b.score - a.score || a.price_pp - b.price_pp);
  else if (S.sort === 'date') L.sort((a,b) => a.depart_date.localeCompare(b.depart_date) || a.price_pp - b.price_pp);
  else L.sort((a,b) => a.price_pp - b.price_pp);
  return L;
}
function card(o, i){
  const n = (S.settings && S.settings.adults) || 2;
  const hot = o.score >= ((S.settings && S.settings.alert_score) || 85) || o.outlier;
  const ap = (S.data.airports || []).find(x => x.code === o.origin);
  const badges = [];
  if (hot) badges.push('<span class="badge hot">Top-Deal</span>');
  if (o.outlier) badges.push('<span class="badge hot">Ungewöhnlich günstig</span>');
  if (o.change && o.change.type === 'down') badges.push(`<span class="badge down">↓ ${eur(o.change.from - o.price_pp)} gefallen</span>`);
  if (o.change && o.change.type === 'up') badges.push(`<span class="badge up">↑ ${eur(o.price_pp - o.change.from)} gestiegen</span>`);
  if (o.change && o.change.type === 'new') badges.push('<span class="badge">Neu</span>');
  if (o.stops_out === 0) badges.push('<span class="badge down">Nonstop hin</span>');
  badges.push(`<span class="badge">${esc(KIND[o.kind] || o.kind)}</span>`);
  badges.push(`<span class="badge">${o.source === 'serpapi' ? 'Live geprüft' + (o.seen_at ? ' am ' + new Date(o.seen_at + 'T12:00:00').toLocaleDateString('de-DE',{day:'2-digit',month:'2-digit'}) : '') : 'Cache-Preis'}</span>`);
  if (o.origin_ring === 'extended') badges.push('<span class="badge warn">Ferner Flughafen</span>');
  const stops = v => v == null ? 'k. A.' : v === 0 ? 'Nonstop' : v + (v === 1 ? ' Stopp' : ' Stopps');
  const total = (o.duration_out_min || 0) + (o.duration_back_min || 0);
  const legs = (o.legs || []).filter(l => l.from);
  const h = o.hist || {};
  return `<article class="card${hot ? ' hot' : ''}" style="animation-delay:${Math.min(i,12)*30}ms">
    <div class="head"><div>
      <div class="price num">${eur(o.price_pp)} <small>p.P.</small></div>
      <div class="total">${eur(o.price_pp * n)} für ${n} Personen</div></div>${ring(o.score)}</div>
    <div class="route"><span>${esc(o.origin)}</span><span class="arrow">→</span><span>${esc(o.destination)}</span>
      ${o.return_from !== o.destination || o.return_to !== o.origin ? `<small>zurück ${esc(o.return_from)} → ${esc(o.return_to)}</small>` : ''}
      <small>${esc(ap ? ap.name + ', ' + ap.road_km + ' km' : '')}</small></div>
    <div class="badges">${badges.join('')}</div>
    <dl class="facts">
      <div><dt>Reisedaten</dt><dd>${dfmt(o.depart_date)} → ${dfmt(o.return_date)} · ${o.stay_days} Tage</dd></div>
      <div><dt>Airline</dt><dd>${esc(o.airlines.map(airline).join(', ') || 'k. A.')}</dd></div>
      <div><dt>Zwischenstopps</dt><dd>hin ${stops(o.stops_out)} · zurück ${stops(o.stops_back)}</dd></div>
      <div><dt>Reisezeit</dt><dd>hin ${hm(o.duration_out_min)} · zurück ${hm(o.duration_back_min)}${total ? ' · gesamt ' + hm(total) : ''}</dd></div>
      <div><dt>Gepäck</dt><dd>${esc(o.baggage)}</dd></div>
      <div><dt>Preisbeobachtung</dt><dd>${h.first_price ? `erst ${eur(h.first_price)} · tiefst ${eur(h.min_price)} · seit ${dfmt(h.first_seen)}` : '–'}</dd></div>
    </dl>
    ${o.risk ? `<div class="risk${/Risiko hoch/.test(o.risk) ? ' high' : ''}">${esc(o.risk)}</div>` : ''}
    ${(o.notes || []).map(t => `<p class="note">${esc(t)}</p>`).join('')}
    ${legs.length ? `<details class="legs"><summary>Flugabschnitte (${legs.length})</summary><ol>${legs.map(l =>
      `<li>${esc(l.from)} → ${esc(l.to || '')} · ${esc(l.depart ? dtfmt(l.depart) : '')} ${esc(l.flight || '')}${l.price ? ' · ' + eur(l.price) : ''}${l.url ? ` · <a href="${esc(l.url)}" target="_blank" rel="noopener">Ticket</a>` : ''}</li>`).join('')}</ol></details>` : ''}
    <div class="actions">
      ${o.booking_url ? `<a class="btn primary sm" href="${esc(o.booking_url)}" target="_blank" rel="noopener">Bei ${esc(o.provider)} ansehen</a>` : ''}
      <button class="btn ghost sm" data-hist="${esc(o.key)}" type="button">Preisverlauf</button>
    </div>
    <div class="links"><span>Gegenprüfen:</span>${checkLinks(o).map(([n,u]) => `<a href="${esc(u)}" target="_blank" rel="noopener">${n}</a>`).join('')}</div>
  </article>`;
}
function renderHero(){
  const L = (S.data && S.data.offers) || [];
  const el = $('#hero');
  if (!L.length){
    const lr = S.data && S.data.last_run;
    el.className = 'hero hero-empty';
    el.innerHTML = `<div><div class="label">Noch keine Treffer</div><h1>Das Radar wartet auf echte Daten</h1>
      <p class="muted">${lr && lr.status === 'no_sources' ? 'Sobald Travelpayouts-Token und/oder SerpApi-Schlüssel als GitHub-Secret hinterlegt sind, erscheinen hier echte Angebote.'
        : 'Beim letzten Suchlauf wurden keine passenden Flüge gefunden oder es gab noch keinen Lauf. Details unter „Quellen“.'}</p></div>`;
    return;
  }
  const o = L[0], n = (S.settings && S.settings.adults) || 2;
  const ins = S.data.insights || {};
  const dests = (ins.destinations || []).slice(0, 6);
  // Radar-Bild: Ziele als Punkte, Entfernung vom Zentrum = Preis
  const maxP = Math.max(...dests.map(d => d.min), 1), minP = Math.min(...dests.map(d => d.min));
  const pts = dests.map((d, i) => {
    const ang = -Math.PI/2 + i * 2*Math.PI/dests.length, r = 28 + 42 * (d.min - minP) / Math.max(1, maxP - minP) + 6 * i;
    return {x: 120 + r*Math.cos(ang), y: 120 + r*Math.sin(ang), d, best: i === 0};
  });
  el.className = 'hero';
  el.innerHTML = `<div><div class="label">Günstigster Treffer gerade</div>
    <div class="big num">${eur(o.price_pp)} <small>p.P.</small></div>
    <p><b>${esc(o.origin)} → ${esc(o.destination)}</b> · ${dfmt(o.depart_date)} bis ${dfmt(o.return_date)} · ${o.stay_days} Tage · ${esc(o.airlines.map(airline).join(', '))}</p>
    <p class="muted">${eur(o.price_pp * n)} für ${n} Personen · Deal-Score ${o.score} · ${o.source === 'serpapi' ? 'live bei Google Flights gesehen' : 'aus dem Aviasales-Cache'}</p></div>
    <svg viewBox="0 0 240 240" role="img" aria-label="Günstigste Ziele, näher am Zentrum = günstiger">
      ${[105,70,35].map(r => `<circle cx="120" cy="120" r="${r}" fill="none" stroke="#1f3a33"/>`).join('')}
      <path d="M120 120 L225 120" stroke="#5ce1b5" stroke-width="2" opacity=".6"><animateTransform attributeName="transform" type="rotate" from="0 120 120" to="360 120 120" dur="6s" repeatCount="indefinite"/></path>
      <circle cx="120" cy="120" r="4" fill="#5ce1b5"/>
      ${pts.map(p => `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${p.best ? 7 : 5}" fill="${p.best ? '#ff7a59' : '#5ce1b5'}"/>
        <text x="${p.x.toFixed(1)}" y="${(p.y + (p.y < 120 ? -11 : 18)).toFixed(1)}" text-anchor="${p.x < 110 ? 'end' : p.x > 130 ? 'start' : 'middle'}" fill="#cfe0e4" font-size="11" font-family="Manrope">${esc(p.d.code)} ${p.d.min}€</text>`).join('')}
    </svg>`;
}
function renderCards(){
  const L = filtered();
  $('#cards').innerHTML = L.length ? L.slice(0, S.shown).map(card).join('')
    : '<div class="empty">Keine Angebote für diesen Filter.</div>';
  $('#moreBtn').hidden = L.length <= S.shown;
  $('#moreBtn').textContent = `Weitere Angebote anzeigen (${L.length - S.shown})`;
}
$('#kindChips').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return;
  $$('#kindChips button').forEach(x => x.classList.toggle('on', x === b)); S.kind = b.dataset.kind; S.shown = 30; renderCards(); });
$('#destFilter').addEventListener('change', e => { S.dest = e.target.value; S.shown = 30; renderCards(); });
$('#sortSel').addEventListener('change', e => { S.sort = e.target.value; renderCards(); });
$('#moreBtn').addEventListener('click', () => { S.shown += 30; renderCards(); });
$('#cards').addEventListener('click', e => { const b = e.target.closest('[data-hist]'); if (b){ showTab('history'); showOfferHist(b.dataset.hist); } });

/* ---------- Einblicke ---------- */
function bars(rows, label, sub){
  if (!rows.length) return '<p class="muted small">Noch keine Daten.</p>';
  const max = Math.max(...rows.map(r => r.min)), min = Math.min(...rows.map(r => r.min));
  return '<div class="bars">' + rows.map(r => `<div class="bar${r.min === min ? ' best' : ''}"><span class="lbl">${label(r)}</span>
    <span class="track"><span class="fill" style="width:${Math.max(6, 100 * r.min / max)}%"></span></span>
    <span class="val">${eur(r.min)}${sub ? `<small>${sub(r)}</small>` : ''}</span></div>`).join('') + '</div>';
}
function renderInsights(){
  const I = (S.data && S.data.insights) || {};
  $('#insOrigins').innerHTML = bars(I.origins || [], r => `${esc(r.code)} <small>${esc(r.name)} · ${r.km ?? '?'} km</small>`,
    r => r.delta_vs_muc == null || r.code === 'MUC' ? (r.code === 'MUC' ? 'Referenz' : '') : (r.delta_vs_muc <= 0 ? `${eur(-r.delta_vs_muc)} günstiger als MUC` : `${eur(r.delta_vs_muc)} teurer als MUC`));
  $('#insDest').innerHTML = bars(I.destinations || [], r => `${esc(r.code)} <small>${esc(r.name)}</small>`);
  $('#insWd').innerHTML = bars(I.weekdays || [], r => esc(r.day), r => `Median ${eur(r.median)}`);
  $('#insStay').innerHTML = bars(I.stays || [], r => r.days + ' Tage');
  const s = S.settings || {}, days = I.days || [], by = Object.fromEntries(days.map(d => [d.date, d.min]));
  if (s.period_from){
    const vals = days.map(d => d.min), lo = Math.min(...vals), hi = Math.max(...vals);
    const out = []; let d = new Date(s.period_from + 'T12:00:00'); const end = new Date(s.period_to + 'T12:00:00');
    while (d <= end && out.length < 120){
      const iso = d.toLocaleDateString('sv-SE'), v = by[iso];
      const t = v == null ? 0 : 1 - (v - lo) / Math.max(1, hi - lo);
      out.push(`<div class="day" style="${v == null ? '' : `background:rgba(92,225,181,${(0.08 + 0.45*t).toFixed(2)})`}">${d.toLocaleDateString('de-DE',{weekday:'short', day:'2-digit', month:'2-digit'})}<b>${v == null ? '–' : eur(v)}</b></div>`);
      d.setDate(d.getDate() + 1);
    }
    $('#insDays').innerHTML = out.join('');
  }
}

/* ---------- Verlauf ---------- */
function lineChart(svg, series, opts={}){
  const draw = () => {
    const W = svg.clientWidth, H = svg.clientHeight;
    const pts = series.filter(p => p[1] != null);
    if (!W || !H) return;
    if (pts.length < 1){ svg.innerHTML = `<text x="${W/2}" y="${H/2}" text-anchor="middle">Noch keine Verlaufsdaten – jeder Suchlauf fügt einen Punkt hinzu.</text>`; return; }
    const P = {l:52, r:16, t:16, b:30}, xs = pts.map(p => new Date(p[0]).getTime()), ys = pts.map(p => p[1]);
    let x0 = Math.min(...xs), x1 = Math.max(...xs); if (x0 === x1){ x0 -= 864e5; x1 += 864e5; }
    let y0 = Math.min(...ys), y1 = Math.max(...ys); const pad = Math.max(20, (y1 - y0) * .15); y0 = Math.max(0, y0 - pad); y1 += pad;
    const X = t => P.l + (t - x0) / (x1 - x0) * (W - P.l - P.r), Y = v => P.t + (1 - (v - y0) / (y1 - y0)) * (H - P.t - P.b);
    const ticks = 4, g = [];
    for (let i = 0; i <= ticks; i++){ const v = y0 + (y1 - y0) * i / ticks;
      g.push(`<line x1="${P.l}" x2="${W - P.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="#1c272e"/><text x="${P.l - 8}" y="${Y(v) + 4}" text-anchor="end">${Math.round(v)} €</text>`); }
    const nx = W < 520 ? 3 : 6;
    const seen = new Set();
    for (let i = 0; i <= nx; i++){ const t = x0 + (x1 - x0) * i / nx;
      const lab = new Date(t).toLocaleDateString('de-DE',{day:'2-digit',month:'2-digit'}); if (seen.has(lab)) continue; seen.add(lab);
      g.push(`<text x="${X(t)}" y="${H - 8}" text-anchor="middle">${new Date(t).toLocaleDateString('de-DE',{day:'2-digit',month:'2-digit'})}</text>`); }
    const d = pts.map((p, i) => (i ? 'L' : 'M') + X(new Date(p[0]).getTime()).toFixed(1) + ' ' + Y(p[1]).toFixed(1)).join(' ');
    const minV = Math.min(...ys), mp = pts.find(p => p[1] === minV);
    svg.innerHTML = g.join('') + `<path d="${d}" fill="none" stroke="#5ce1b5" stroke-width="2.5" stroke-linejoin="round"/>` +
      pts.map(p => `<circle cx="${X(new Date(p[0]).getTime())}" cy="${Y(p[1])}" r="3.5" fill="#5ce1b5"><title>${dfmt(p[0])}: ${eur(p[1])}</title></circle>`).join('') +
      `<circle cx="${X(new Date(mp[0]).getTime())}" cy="${Y(minV)}" r="6" fill="none" stroke="#ff7a59" stroke-width="2"/>`;
  };
  if (svg._ro) svg._ro.disconnect();
  svg._ro = new ResizeObserver(draw); svg._ro.observe(svg); draw();
}
function renderHistory(){
  const daily = (S.data && S.data.daily) || [], dest = $('#histDest').value;
  const series = daily.map(d => [d.date, dest ? (d.by_dest || {})[dest] : d.best]);
  lineChart($('#histFig svg'), series);
  const v = series.filter(p => p[1] != null).map(p => p[1]);
  $('#histNote').textContent = v.length ? `Erster Wert ${eur(v[0])}, aktuell ${eur(v[v.length-1])}, Tiefstwert ${eur(Math.min(...v))} (orange markiert).` : '';
}
function showOfferHist(key){
  const h = ((S.data && S.data.history) || {})[key]; const o = ((S.data && S.data.offers) || []).find(x => x.key === key);
  if (!h) return;
  $('#offerHist').hidden = false;
  $('#offerHistTitle').textContent = o ? `Verlauf: ${o.origin} → ${o.destination}, ${dfmt(o.depart_date)} – ${dfmt(o.return_date)}` : 'Verlauf';
  const lc = h.last_change;
  $('#offerHistKv').innerHTML = `<span>Erster Preis <b>${eur(h.first_price)}</b> (${dfmt(h.first_seen)})</span><span>Aktuell <b>${eur(h.current)}</b></span>
    <span>Tiefster <b>${eur(h.min_price)}</b> (${dfmt(h.min_date)})</span><span>Letzte Änderung <b>${lc ? `${eur(lc.from)} → ${eur(lc.to)} am ${dfmt(lc.date)}` : 'keine'}</b></span>`;
  lineChart($('#offerHistFig svg'), h.points);
  $('#offerHist').scrollIntoView({behavior:'smooth', block:'start'});
}
$('#histDest').addEventListener('change', renderHistory);

/* ---------- Quellen ---------- */
function renderSources(){
  const d = S.data || {}, label = {ok:'abgefragt', partial:'teilweise', error:'Fehler', not_queried:'nicht abgefragt', skipped:'übersprungen', running:'läuft'};
  $('#srcTable').innerHTML = '<thead><tr><th>Quelle</th><th>Status</th><th>Anfragen</th><th>Fehler</th><th>Hinweis</th></tr></thead><tbody>' +
    (d.sources || []).map(s => `<tr><td>${esc(s.label || s.name)}</td><td><span class="pill ${esc(s.status)}">${esc(label[s.status] || s.status)}</span></td>
      <td class="n">${s.requests ?? '–'}</td><td class="n">${s.errors ?? '–'}</td>
      <td>${esc(s.message || '')}${(s.error_samples || []).length ? '<br><span class="muted small">' + s.error_samples.map(esc).join('<br>') + '</span>' : ''}</td></tr>`).join('') + '</tbody>';
  const m = d.serp_month; $('#serpUsage').textContent = m ? `Google-Flights-Kontingent ${m.month}: ${m.used} von ${m.budget} Abfragen verbraucht (SerpApi Free-Plan: 250/Monat).` : '';
  $('#runs').innerHTML = (d.runs || []).map(r => `<div class="run"><b>${dtfmt(r.at)}</b> · ${r.trigger === 'schedule' ? 'automatisch' : 'manuell'} ·
    <span class="pill ${r.status === 'ok' ? 'ok' : r.status === 'partial' ? 'partial' : 'error'}">${esc(r.status)}</span> · ${r.offers} Angebote · ${r.seconds} s
    ${r.alerts && r.alerts.length ? ' · Alarm: ' + esc(r.alerts.join(', ')) : ''}${r.fatal ? `<br><span class="muted">${esc(r.fatal)}</span>` : ''}
    <ul>${(r.log || []).map(l => `<li>${esc(l)}</li>`).join('')}</ul></div>`).join('') || '<p class="muted">Noch keine Läufe.</p>';
}

/* ---------- Einstellungen ---------- */
const DESTS = {MNL:'Manila',CEB:'Cebu',BKK:'Bangkok',HKT:'Phuket',CNX:'Chiang Mai',SGN:'Ho-Chi-Minh-Stadt',HAN:'Hanoi',DAD:'Da Nang',DPS:'Bali',CGK:'Jakarta',KUL:'Kuala Lumpur',SIN:'Singapur',PNH:'Phnom Penh'};
function fillSettings(){
  const s = S.settings; if (!s) return;
  const f = $('#setForm');
  for (const el of f.elements){
    if (!el.name) continue;
    if (el.name.startsWith('home_')){ el.value = (s.home || {})[el.name.slice(5)] ?? ''; continue; }
    if (el.type === 'checkbox') el.checked = !!s[el.name]; else if (s[el.name] != null) el.value = s[el.name];
  }
  $('#destChips').innerHTML = Object.entries(DESTS).map(([c, n]) => `<button type="button" data-d="${c}" class="${(s.destinations || []).includes(c) ? 'on' : ''}">${n} (${c})</button>`).join('');
  const ap = (S.data && S.data.airports) || [];
  $('#airportPreview').textContent = ap.length ? 'Nearby Airport Finder (letzter Lauf): ' + ap.map(a => `${a.code} ${a.road_km} km${a.ring === 'extended' ? '*' : ''}`).join(', ') + '  (* nur bei erheblicher Ersparnis)' : '';
}
$('#destChips').addEventListener('click', e => { const b = e.target.closest('button'); if (b) b.classList.toggle('on'); });
async function putFile(name, obj, msg){
  let sha;
  try{ sha = (await gh(`/contents/docs/data/${name}?ref=main`)).sha; }catch{}
  const content = btoa(unescape(encodeURIComponent(JSON.stringify(obj))));
  await gh(`/contents/docs/data/${name}`, {method:'PUT', body:JSON.stringify({message:msg, content, sha, branch:'main'})});
}
$('#setForm').addEventListener('submit', async e => {
  e.preventDefault();
  if (!S.token){ $('#setMsg').textContent = 'Zum Speichern zuerst unten den GitHub-Zugang hinterlegen.'; return; }
  const f = e.target, s = {...(S.settings || {})}, num = new Set(['stay_min','stay_max','adults','max_budget_pp','max_stops','max_distance_km','extended_distance_km','extended_min_saving_eur','frequency_hours','serpapi_per_run','serpapi_monthly_budget','alert_score','alert_price_pp','min_connection_minutes']);
  for (const el of f.elements){
    if (!el.name || el.name.startsWith('home_')) continue;
    s[el.name] = el.type === 'checkbox' ? el.checked : num.has(el.name) ? Number(el.value) : el.value;
  }
  s.home = {name:f.home_name.value, lat:Number(f.home_lat.value), lon:Number(f.home_lon.value)};
  s.destinations = $$('#destChips button.on').map(b => b.dataset.d);
  if (!s.destinations.length){ $('#setMsg').textContent = 'Bitte mindestens ein Ziel wählen.'; return; }
  if (s.stay_max < s.stay_min || s.period_to < s.period_from){ $('#setMsg').textContent = 'Bitte Zeitraum und Aufenthaltsdauer prüfen.'; return; }
  $('#saveBtn').disabled = true; $('#setMsg').textContent = 'Speichere …';
  try{ await putFile('settings.enc', await encrypt(s), 'Einstellungen geändert'); S.settings = s; $('#setMsg').textContent = 'Gespeichert. Gilt ab dem nächsten Suchlauf.'; }
  catch(err){ $('#setMsg').textContent = 'Fehler: ' + err.message; }
  $('#saveBtn').disabled = false;
});
$('#accessForm').addEventListener('submit', async e => {
  e.preventDefault();
  const t = $('#ghToken').value.trim(); if (!t) return;
  $('#accessMsg').textContent = 'Prüfe …';
  const old = S.token; S.token = t;
  try{
    const r = await gh(''); if (!r.permissions || !r.permissions.push) throw new Error('Token hat keine Schreibrechte für ' + repo);
    await putFile('access.enc', await encrypt({token:t}), 'Zugang hinterlegt');
    $('#ghToken').value = ''; $('#accessMsg').textContent = 'Gespeichert. Funktioniert jetzt auch für alle anderen mit dem Passwort.';
    renderStatus(); renderAccess(); checkRuns();
  }catch(err){ S.token = old; $('#accessMsg').textContent = 'Fehler: ' + err.message; }
});
function renderAccess(){
  $('#accessState').textContent = S.token ? `Eingerichtet für ${repo}. Ein neues Token hier ersetzt das alte.`
    : `Noch nicht eingerichtet. Repository: ${repo || 'unbekannt'}. Das Token wird mit eurem Passwort verschlüsselt im Repository gespeichert.`;
}

/* ---------- Tabs & Gesamtaufbau ---------- */
function showTab(name){
  $$('.tabs button').forEach(b => b.setAttribute('aria-selected', b.dataset.tab === name));
  $$('.tab').forEach(t => t.hidden = t.id !== 'tab-' + name);
  if (name === 'history') renderHistory();
}
$('.tabs').addEventListener('click', e => { const b = e.target.closest('button'); if (b) showTab(b.dataset.tab); });
function renderAll(){
  const dests = [...new Set(((S.data && S.data.offers) || []).map(o => o.destination))].sort();
  const opt = dests.map(d => `<option value="${esc(d)}">${esc(DESTS[d] || d)} (${esc(d)})</option>`).join('');
  $('#destFilter').innerHTML = '<option value="">Alle Ziele</option>' + opt; $('#destFilter').value = dests.includes(S.dest) ? S.dest : (S.dest = '');
  $('#histDest').innerHTML = '<option value="">Alle Ziele</option>' + opt;
  renderStatus(); renderHero(); renderCards(); renderInsights(); renderSources(); fillSettings(); renderAccess();
  if (!$('#tab-history').hidden) renderHistory();
}
boot().catch(e => { $('#login').hidden = false; $('#loginMsg').textContent = 'Fehler beim Laden: ' + e.message; });
}
