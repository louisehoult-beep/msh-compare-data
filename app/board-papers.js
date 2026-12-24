/* Medical Sales Intelligence Hub, "Board papers": items read from published
   NHS England, Integrated Care Board (ICB) and NHS trust board papers, with how
   they are sourced and checked. Mounts on #msh-boardpapers (app/icb-watch.js
   places it under the ICB watch on the NHS structure page).

   Data: data/board-papers-news.json and data/trust-board-papers-news.json,
   written by the weekday-night board-papers job. Every item has passed
   scripts/board_papers.py verify (its quote was found on the stated page).
   Every count on this panel is worked out from those files at load. */
(function () {
  var MOUNT = document.getElementById('msh-boardpapers');
  if (!MOUNT) return;
  var RAW = 'https://raw.githubusercontent.com/louisehoult-beep/msh-compare-data/main/';
  var CB = '?cb=' + new Date().toISOString().slice(0, 13);
  var PAGE = 15;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function ukDate(iso) {
    var p = String(iso || '').slice(0, 10).split('-');
    return p.length === 3 ? p[2] + '/' + p[1] + '/' + p[0] : String(iso || '');
  }
  function safeUrl(u) { return /^https?:\/\//i.test(u || '') ? u : '#'; }
  function get(f) {
    return fetch(RAW + f + CB).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }

  var CSS = '.bdp,.bdp *{box-sizing:border-box}.bdp{overflow-wrap:anywhere;margin-top:22px;background:#fff;border:1px solid #e7e1d4;border-top:3px solid #b8902f;border-radius:12px;padding:20px 22px;color:#11202f;font-size:14px;line-height:1.55}'
    + '.bdp h3{font-size:18px;margin:0 0 4px;color:#11202f}.bdp h4{font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:#6b5a2a;margin:18px 0 8px}'
    + '.bdp p{color:#37485a;margin:0 0 10px}.bdp li{color:#11202f;margin:0 0 6px}'
    + '.bdp .bdp-stats{display:flex;flex-wrap:wrap;gap:10px;margin:8px 0 14px}'
    + '.bdp .bdp-stat{background:#0e1b2a;border-radius:10px;padding:10px 14px;min-width:150px}'
    + '.bdp .bdp-stat b{display:block;font-size:22px;color:#E0BE8E}.bdp .bdp-stat span{font-size:12.5px;color:#EDE7DC}'
    + '.bdp .bdp-how{background:#f3ead2;border-left:3px solid #b8902f;padding:12px 16px;margin:0 0 6px}.bdp .bdp-how p,.bdp .bdp-how li{color:#11202f}'
    + '.bdp .bdp-controls{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0 10px}'
    + '.bdp select,.bdp input{font:inherit;font-size:13.5px;padding:7px 10px;border:1px solid #d9d1bf;border-radius:8px;background:#fff;color:#11202f;max-width:100%}'
    + '.bdp .bdp-item{border-bottom:1px solid #efe9dd;padding:11px 0}.bdp .bdp-when{font-size:12px;color:#37485a;font-weight:600}'
    + '.bdp .bdp-item b{color:#11202f}.bdp details summary{cursor:pointer;color:#6b5a2a;font-size:13px;margin-top:4px}'
    + '.bdp blockquote{margin:6px 0;padding:6px 12px;border-left:3px solid #b8902f;background:#fdfcf9;color:#11202f;font-size:13.5px}'
    + '.bdp a{color:#6b5a2a;text-decoration:underline}'
    + '.bdp button{font:600 13px Helvetica,Arial,sans-serif;padding:8px 16px;border:1px solid #b8902f;border-radius:8px;background:#0e1b2a;color:#E0BE8E;cursor:pointer;margin-top:10px}'
    + '@media(max-width:640px){.bdp{padding:16px}.bdp .bdp-controls select,.bdp .bdp-controls input{width:100%}}';

  function pageLabel(p) { return typeof p === 'number' || /^\d+$/.test(p) ? 'page ' + p : p; }

  function itemHtml(it) {
    return '<div class="bdp-item"><div class="bdp-when">' + ukDate(it.meetingDate) + ' · ' + esc(it.board) + '</div>'
      + '<b>' + esc(it.headline) + '</b>'
      + '<details><summary>What the paper says, and the source</summary>'
      + '<p>' + esc(it.detail) + '</p><blockquote>&#8220;' + esc(it.quote) + '&#8221;</blockquote>'
      + '<p><a href="' + esc(safeUrl(it.paperUrl)) + '" target="_blank" rel="noopener">' + esc(it.paperTitle) + ' &#8599;</a>, '
      + esc(pageLabel(it.page)) + ' · quote checked against the source ' + ukDate(it.verifiedOn)
      + (it.screened ? ' · long pack: keyword-screened, not read in full' : '') + '</p></details></div>';
  }

  function render(icbDoc, trustDoc, watch) {
    var icbItems = icbDoc.items.filter(function (i) { return i.verifiedOn; });
    var trustItems = (trustDoc.items || []).filter(function (i) { return i.verifiedOn; });
    var all = icbItems.concat(trustItems).sort(function (a, b) {
      return String(b.meetingDate).localeCompare(String(a.meetingDate));
    });
    var live = (watch.icbs || []).map(function (i) { return i.code; });
    var icbs = {}, trusts = {}, screened = 0, lastChecked = '';
    icbItems.forEach(function (i) {
      (i.boardCodes || []).forEach(function (c) { if (live.indexOf(c) >= 0) icbs[c] = 1; });
    });
    trustItems.forEach(function (i) { trusts[i.odsCode] = i.board; });
    all.forEach(function (i) {
      if (i.screened) screened++;
      if (i.verifiedOn > lastChecked) lastChecked = i.verifiedOn;
    });
    var names = [];
    all.forEach(function (i) { if (names.indexOf(i.board) < 0) names.push(i.board); });
    names.sort();
    var nT = Object.keys(trusts).length;

    function stat(n, label) { return '<div class="bdp-stat"><b>' + esc(n) + '</b><span>' + esc(label) + '</span></div>'; }

    MOUNT.innerHTML = '<style>' + CSS + '</style><div class="bdp">'
      + '<h3>Board papers: what NHS England, ICBs and trusts are saying</h3>'
      + '<div class="bdp-stats">'
      + stat(Object.keys(icbs).length + ' of ' + live.length, 'Integrated Care Boards (ICBs) with items')
      + stat(nT, 'NHS trusts with items')
      + stat(all.length, 'items, each quote checked at source')
      + stat(icbDoc.asOf, 'last update')
      + '</div>'
      + '<div class="bdp-how"><h4 style="margin-top:0">How this is sourced and checked</h4><ul>'
      + '<li><b>Source:</b> the public board papers each organisation publishes on its own website. Coverage is NHS England, England’s ICBs and ' + nT + ' acute and specialist NHS trusts. It does not cover every trust.</li>'
      + '<li><b>How often:</b> an automated check runs on weekday nights for new NHS England and ICB papers, and works through the trusts in turn. A missed night is picked up by the next run.</li>'
      + '<li><b>Finding and summarising:</b> software reads each new paper and picks out what matters to a medical sales team, with the meeting date, page and a short quote. Packs over 60 pages are screened by keyword and only the matching pages read (' + screened + ' items come from such packs).</li>'
      + '<li><b>Checking:</b> a second, separate program re-opens the source and confirms the quote is on the stated page. An item that fails is held back. Latest checks: ' + ukDate(lastChecked) + '.</li>'
      + '<li><b>Limits:</b> the headline and summary are written by software and are not checked by a person. Open the paper before you rely on an item or advise someone from it. A topic not listed here may still be in a paper.</li>'
      + '</ul></div>'
      + '<h4>Items</h4><div class="bdp-controls">'
      + '<select id="bdp-kind" aria-label="Type of organisation"><option value="">All organisations</option><option value="icb">NHS England and ICBs</option><option value="trust">NHS trusts</option></select>'
      + '<select id="bdp-org" aria-label="Organisation"><option value="">Choose one organisation</option>' + names.map(function (n) { return '<option>' + esc(n) + '</option>'; }).join('') + '</select>'
      + '<input id="bdp-q" type="search" placeholder="Search, for example endoscopy" aria-label="Search board paper items"></div>'
      + '<p id="bdp-count" aria-live="polite"></p><div id="bdp-list"></div><button type="button" id="bdp-more">Show more</button></div>';

    var kind = document.getElementById('bdp-kind'), org = document.getElementById('bdp-org'),
        q = document.getElementById('bdp-q'), list = document.getElementById('bdp-list'),
        more = document.getElementById('bdp-more'), count = document.getElementById('bdp-count'), shown = PAGE;

    function draw() {
      var t = (q.value || '').toLowerCase().trim();
      var hits = all.filter(function (i) {
        if (kind.value && (kind.value === 'trust') !== !!i.odsCode) return false;
        if (org.value && i.board !== org.value) return false;
        return !t || (i.board + ' ' + i.headline + ' ' + i.detail + ' ' + i.quote + ' ' + i.category).toLowerCase().indexOf(t) >= 0;
      });
      count.textContent = hits.length + (hits.length === 1 ? ' item' : ' items') + ', newest meeting first.';
      list.innerHTML = hits.slice(0, shown).map(itemHtml).join('');
      more.style.display = hits.length > shown ? '' : 'none';
    }
    [kind, org, q].forEach(function (el) {
      el.addEventListener(el === q ? 'input' : 'change', function () { shown = PAGE; draw(); });
    });
    more.addEventListener('click', function () { shown += PAGE; draw(); });
    draw();
  }

  Promise.all([
    get('data/board-papers-news.json'),
    get('data/trust-board-papers-news.json'),
    get('data/icb-watch.json')
  ]).then(function (r) { render(r[0], r[1], r[2]); }).catch(function () {
    MOUNT.innerHTML = '<div style="color:#11202f;background:#f3ead2;padding:12px 14px;border-radius:8px;">Board papers are temporarily unavailable. Please try again shortly.</div>';
  });
})();
