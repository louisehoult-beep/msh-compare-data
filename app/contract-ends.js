/* Contracts ending soon (/medical-sales-hub/contracts-ending/). DRAFT.
   List from data/contract-ends.json (scripts/build_contract_ends.py).
   Follow = the member's Hub star (app/hub-account.js), so a followed contract
   also shows in Saved on My Hub. Nothing is sent from here.
   Loaded with new Function(). */
(function () {
  'use strict';
  var RAW = 'https://raw.githubusercontent.com/louisehoult-beep/msh-compare-data/main/';
  var root = document.getElementById('msh-contractends');
  if (!root || root.getAttribute('data-on')) { return; }
  root.setAttribute('data-on', '1');
  var DATA_URL = window.MSH_CE_DATA || RAW + 'data/contract-ends.json';
  var ACCOUNT_URL = window.MSH_CE_ACCOUNT || RAW + 'app/hub-account.js';
  var PAGE = 40;
  var data, account, shown = PAGE;
  var f = { months: 12, spec: '', q: '', sup: '', buyer: '', mine: false };

  var css = '.msh-ce .filters{display:flex;flex-wrap:wrap;gap:12px;background:#fff;border:1px solid #DDD5C6;border-radius:10px;padding:16px;margin:18px 0}'
    + '.msh-ce label{display:flex;flex-direction:column;gap:5px;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:#0B1C33;flex:1 1 180px;min-width:0}'
    + '.msh-ce input[type=text],.msh-ce select{font:inherit;font-size:15px;font-weight:400;letter-spacing:0;text-transform:none;padding:9px 10px;border:1px solid #C9BFAC;border-radius:6px;background:#fff;color:#0B1C33;width:100%;min-width:0;height:42px}'
    + '.msh-ce .windows{display:flex;flex-wrap:wrap;gap:6px;flex:1 1 100%;align-items:center}'
    + '.msh-ce button{font:inherit;font-size:13px;font-weight:600;cursor:pointer;border:1px solid #0B1C33;background:#fff;color:#0B1C33;border-radius:999px;padding:8px 16px;min-height:38px}'
    + '.msh-ce button[aria-pressed=true]{background:#0B1C33;color:#fff}'
    + '.msh-ce button:focus-visible,.msh-ce input:focus-visible,.msh-ce select:focus-visible,.msh-ce a:focus-visible{outline:3px solid #A8842C;outline-offset:2px}'
    + '.msh-ce .count{font-size:14px;margin:6px 0 12px}'
    + '.msh-ce ul{list-style:none;margin:0;padding:0}'
    + '.msh-ce li{display:grid;grid-template-columns:150px minmax(0,1fr) 118px;gap:18px;background:#fff;border:1px solid #DDD5C6;border-radius:10px;padding:18px;margin:0 0 10px}'
    + '.msh-ce .when b{display:block;font-family:\'Cormorant Garamond\',Georgia,serif;font-size:27px;font-weight:600;line-height:1.1}'
    + '.msh-ce .when span{font-size:12.5px;color:#5A5346}'
    + '.msh-ce h3{font-size:16px;line-height:1.4;margin:0 0 6px;font-weight:600;overflow-wrap:anywhere}'
    + '.msh-ce h3 a{color:#0B1C33;text-decoration:underline;text-decoration-color:#A8842C;text-underline-offset:3px}'
    + '.msh-ce p{margin:0 0 4px;font-size:14px;line-height:1.55;overflow-wrap:anywhere}'
    + '.msh-ce .k{color:#5A5346}'
    + '.msh-ce .tag{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;border:1px solid #4A1526;color:#4A1526;border-radius:4px;padding:2px 7px;margin:0 6px 6px 0}'
    + '.msh-ce .src{font-size:12px;color:#5A5346;margin-top:6px}'
    + '.msh-ce .act{text-align:right}'
    + '.msh-ce details p{margin-top:6px}.msh-ce summary{cursor:pointer;font-size:13px}'
    + '.msh-ce .note{font-size:13px;line-height:1.6;color:#3C3830;border-top:1px solid #C9BFAC;margin-top:22px;padding-top:16px}'
    + '@media (max-width:640px){.msh-ce li{grid-template-columns:minmax(0,1fr);gap:8px}.msh-ce .act{text-align:left}.msh-ce label{flex-basis:100%}}';

  function esc(s) { return String(s === null || s === undefined ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function uk(d) { return d ? d.slice(8, 10) + '/' + d.slice(5, 7) + '/' + d.slice(0, 4) : ''; }
  function iso(d) { return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); }
  var TODAY = iso(new Date());
  function until(months) { var d = new Date(); d.setDate(Math.min(d.getDate(), 28)); d.setMonth(d.getMonth() + months); return iso(d); }
  function days(end) { return Math.round((Date.parse(end) - Date.parse(TODAY)) / 86400000); }
  function followed(x) { return !!account && account.isStarred(x.u); }
  function has(text, part) { return !part || String(text).toLowerCase().indexOf(part.toLowerCase()) !== -1; }

  function match() {
    var last = until(f.months);
    var words = f.q.toLowerCase().split(/\s+/).filter(Boolean);
    return data.items.filter(function (x) {
      if (x.end < TODAY) { return false; }
      if (f.mine) { if (!followed(x)) { return false; } } else if (x.end > last) { return false; }
      if (f.spec && x.spec !== f.spec) { return false; }
      if (!has(x.sup.join(' | '), f.sup) || !has(x.b, f.buyer)) { return false; }
      var all = (x.t + ' ' + x.b + ' ' + x.sup.join(' ') + ' ' + (data.specialities[x.spec] || '')).toLowerCase();
      return words.every(function (w) { return all.indexOf(w) !== -1; });
    });
  }

  function suppliers(x) {
    if (!x.sup.length) { return 'not stated'; }
    if (x.sup.length <= 4) { return esc(x.sup.join(', ')); }
    return esc(x.sup.slice(0, 4).join(', ')) + '<details><summary>and ' + (x.sup.length - 4) + ' more</summary><p>' + esc(x.sup.slice(4).join(', ')) + '</p></details>';
  }

  function row(x) {
    var n = days(x.end), on = followed(x);
    var ext = x.max ? 'latest possible end ' + uk(x.max) : (x.opt ? 'no latest date stated' : (x.src === 'f' ? 'not stated' : 'not held. Check the notice'));
    var src = x.src === 'f' ? 'Find a Tender' : (x.src === 'c' ? 'Contracts Finder' : 'the source');
    return '<li><div class="when"><b>' + uk(x.end) + '</b><span>' + (n === 0 ? 'Ends today' : 'in ' + n + (n === 1 ? ' day' : ' days')) + '</span></div><div>'
      + (x.fw ? '<span class="tag">Framework agreement</span>' : '')
      + (data.specialities[x.spec] ? '<span class="tag">' + esc(data.specialities[x.spec]) + '</span>' : '')
      + '<h3><a href="' + esc(x.u) + '" target="_blank" rel="noopener">' + esc(x.t) + '</a></h3>'
      + '<p><span class="k">Buyer:</span> ' + esc(x.b) + '</p>'
      + '<div style="font-size:14px;line-height:1.55;margin-bottom:4px"><span class="k">' + (x.fw ? 'Suppliers named on this notice' : 'Supplier') + ':</span> ' + suppliers(x) + '</div>'
      + '<p><span class="k">Start:</span> ' + (x.start ? uk(x.start) : 'not stated') + ' &nbsp; <span class="k">Extension:</span> ' + ext + '</p>'
      + (x.opt ? '<details><summary>Extension wording on the notice</summary><p>' + esc(x.opt) + '</p></details>' : '')
      + '<p class="src"><a href="' + esc(x.u) + '" target="_blank" rel="noopener">Source: ' + src + ' notice</a>, published ' + uk(x.pub) + ', read ' + uk(x.read) + '.</p></div>'
      + '<div class="act"><button type="button" data-u="' + esc(x.u) + '" aria-pressed="' + on + '">' + (on ? 'Following' : 'Follow') + '</button></div></li>';
  }

  function paint() {
    var list = match(), out = root.querySelector('.results');
    var where = f.mine && account && account._where !== 'account' ? ' Saved in this browser only.' : '';
    root.querySelector('.count').textContent = list.length + (list.length === 1 ? ' contract' : ' contracts')
      + (f.mine ? ' followed.' : ' ending in the next ' + f.months + ' months.') + where;
    out.innerHTML = list.length ? '<ul>' + list.slice(0, shown).map(row).join('') + '</ul>'
      + (list.length > shown ? '<p><button type="button" class="more">Show ' + Math.min(PAGE, list.length - shown) + ' more</button></p>' : '')
      : '<p>' + (f.mine ? 'You do not follow any contract on this list yet.' : 'No contract on this list matches these filters.') + '</p>';
    Array.prototype.forEach.call(root.querySelectorAll('[data-m]'), function (b) {
      b.setAttribute('aria-pressed', String(!f.mine && Number(b.getAttribute('data-m')) === f.months));
    });
    root.querySelector('[data-mine]').setAttribute('aria-pressed', String(f.mine));
  }

  function options(field) {
    var seen = {};
    data.items.forEach(function (x) { [].concat(x[field]).forEach(function (v) { seen[v] = 1; }); });
    return Object.keys(seen).sort().map(function (v) { return '<option value="' + esc(v) + '">'; }).join('');
  }

  function draw() {
    var c = data.coverage, a = c.frameworkAwards, h = c.tenderHistory;
    var specs = Object.keys(data.specialities).sort(function (x, y) { return data.specialities[x].localeCompare(data.specialities[y]); });
    root.className = 'msh-ce';
    root.innerHTML = '<style>' + css + '</style><div class="filters">'
      + '<div class="windows" role="group" aria-label="Ending within">' + [3, 6, 12, 18].map(function (m) { return '<button type="button" data-m="' + m + '">' + m + ' months</button>'; }).join('') + '<button type="button" data-mine>Following</button></div>'
      + '<label>Speciality<select data-f="spec"><option value="">All specialities</option>' + specs.map(function (s) { return '<option value="' + esc(s) + '">' + esc(data.specialities[s]) + '</option>'; }).join('') + '</select></label>'
      + '<label>Keyword<input type="text" data-f="q" autocomplete="off" placeholder="for example catheter"></label>'
      + '<label>Supplier<input type="text" data-f="sup" list="ce-sup" autocomplete="off"></label>'
      + '<label>Buyer<input type="text" data-f="buyer" list="ce-buyer" autocomplete="off"></label>'
      + '<datalist id="ce-sup">' + options('sup') + '</datalist><datalist id="ce-buyer">' + options('b') + '</datalist></div>'
      + '<p class="count" role="status"></p><div class="results"></div>'
      + '<div class="note"><p><b>What this list holds.</b> Award notices for medical equipment, medicines and speciality services where the notice states an end date. List built ' + uk(data.generated) + '.</p>'
      + '<p>Not every notice states an end date. In the Hub award files, ' + h.withEnd.toLocaleString('en-GB') + ' of ' + h.awards.toLocaleString('en-GB') + ' award records and ' + a.withEnd.toLocaleString('en-GB') + ' of ' + a.notices.toLocaleString('en-GB') + ' Find a Tender award notices do. The two files overlap. A contract without a date is not on this list.</p>'
      + '<p>An end date does not show that a new competition will follow. A contract can be extended, changed or ended early. Being named on a notice does not show that a company is on a framework today. Open the notice to check.</p>'
      + '<p>Transparency notices for planned direct awards (UK5) are left out. Following a contract saves it for you. It does not send an email or a phone alert.</p></div>';
    root.addEventListener('input', function (e) {
      var k = e.target.getAttribute('data-f');
      if (k) { f[k] = e.target.value.trim(); shown = PAGE; paint(); }
    });
    root.addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('button') : null;
      if (!b) { return; }
      if (b.hasAttribute('data-m')) { f.months = Number(b.getAttribute('data-m')); f.mine = false; shown = PAGE; paint(); return; }
      if (b.hasAttribute('data-mine')) { f.mine = !f.mine; shown = PAGE; paint(); return; }
      if (b.className === 'more') { shown += PAGE; paint(); return; }
      var u = b.getAttribute('data-u');
      if (!u || !account) { return; }
      var x = data.items.filter(function (i) { return i.u === u; })[0];
      function done(cur) { if (cur) { account._where = cur.where; } paint(); }
      if (account.isStarred(u)) {
        account.unstar(u).then(done);
        paint();
        return;
      }
      account.load().then(function (cur) {
        if (cur.state.stars.length >= 200) { root.querySelector('.count').textContent = 'You have 200 saved items, which is the limit. Remove one on My Hub first.'; return; }
        account.star({ u: u, t: 'Contract ends ' + uk(x.end) + ': ' + x.t, k: 'page' }).then(done);
        paint();
      });
    });
    paint();
  }

  function fail() { root.innerHTML = '<p>The contract list is temporarily unavailable. Please try again shortly.</p>'; }
  function get(url) { return fetch(url, { cache: 'no-cache' }).then(function (r) { if (!r.ok) { throw new Error(r.status); } return r; }); }
  var acc = window.MSH_ACCOUNT ? Promise.resolve() : get(ACCOUNT_URL).then(function (r) { return r.text(); }).then(function (s) { (new Function(s))(); });
  get(DATA_URL).then(function (r) { return r.json(); }).then(function (d) {
    data = d;
    draw();
    acc.then(function () {
      account = window.MSH_ACCOUNT;
      return account.load().then(function (cur) { account._where = cur.where; paint(); });
    }).catch(function () {});
  }).catch(fail);
})();
