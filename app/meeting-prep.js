/* Medical Sales Intelligence Hub — Meeting Prep + Product Comparison ("Help me prepare")
   Company + speciality + trust + WHO you're meeting -> a tailored brief:
   competitors & how you stack up, the right angle for that audience, the value
   case, frameworks, national context, trust strategy and who to look up.
   Reads the live supplier index + curated seed + prep-config. Served from GitHub. */
(function () {
  var MOUNT = document.getElementById('msh-meeting-prep');
  if (!MOUNT) return;
  var BASE = 'https://raw.githubusercontent.com/louisehoult-beep/msh-compare-data/main/';
  var GOLD = '#a8842c', INK = '#20303f', LINE = '#e6e2d8', PANEL = '#ffffff', SOFT = '#f7f5ef';
  // Cache-buster changes once a day (matches the daily pipeline rebuild), not
  // on every page view — see 17/08/2026 note in hub-search.js.
  var CB = '?cb=' + new Date().toISOString().slice(0, 10);
  var IDX = BASE + 'data/supplier-index.json' + CB;
  var CFG = BASE + 'data/prep-config.json' + CB;
  var SEED = BASE + 'data/supplier-seed.json' + CB;
  var SPECMAP = BASE + 'data/speciality-map.json' + CB;
  var PRODUCTS = BASE + 'data/supplier-products.json' + CB;
  /* Every trust in the directory now gets a real profile, not a "no profile
     yet" note with three search links. Two files already in this repo carry
     verified, sourced facts for almost all of them and neither was being read:
     trust-contacts.json (Find a Tender named buyers, refreshed daily) and
     trust-pressures.json (the publishers' own RTT / CQC / Never Event / ERIC
     figures). Both are optional — if either fails the tool degrades to what it
     showed before rather than breaking the brief. */
  /* Named NHS contacts are members-only and no longer live in the public repo.
     They come from the Hub's gated endpoint, which needs the REST nonce the
     MSH Gated Data API snippet puts in the page head for logged-in users.
     No nonce means no member session, so we ask for nothing and the panel
     falls back to its honest empty state. */
  var GATE = (window.MSH_GATE && window.MSH_GATE.nonce) ? window.MSH_GATE : null;
  function fetchGated(name){
    if (!GATE) { return Promise.resolve(null); }
    return fetch(GATE.root + 'data/' + name, {
      credentials: 'same-origin',
      headers: { 'X-WP-Nonce': GATE.nonce }
    }).then(function(r){ return r.ok ? r.json() : null; });
  }
  var PRESSURES = BASE + 'data/trust-pressures.json' + CB;
  /* JAG endoscopy accreditation, per trust (16/11/2026, data/trust-jag.json,
     scripts/refresh_trust_jag.py). The Joint Advisory Group's participating
     services register is the first thing an endoscopy conversation turns on,
     and the Hub held it only as a national aggregate, so a trust profile could
     say nothing about it. Fails soft: a trust with no JAG panel is a trust the
     register does not name, which the panel says in those words rather than
     leaving a reader to read silence as "not accredited". */
  var TRUSTJAG = BASE + 'data/trust-jag.json' + CB;
  /* The NHS Supply Chain catalogue cache, read for one thing only: to list a
     supplier's products the way Product Comparison does, one per catalogue
     brand line, instead of the grouped seed search terms (30/09/2026). Fails
     soft to the seed labels as they were. */
  var NHSSC = BASE + 'data/nhssc-cache.json' + CB;
  /* Items from each trust's own board papers (24/12/2026). Fails soft. */
  var TRUSTBOARD = BASE + 'data/trust-board-papers-news.json' + CB;
  /* The Hub's one product-type vocabulary, used to rank competitors by the
     kind of product they sell (20/11/2026). Fails soft. */
  var PTYPES_URL = BASE + 'data/product-types.json' + CB;

  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function el(tag, css, html){ var e = document.createElement(tag); if (css) e.style.cssText = css; if (html != null) e.innerHTML = html; return e; }

  /* company-match:start
     Company finder (added 30/09/2026 after a live demo). The company picker is a
     plain <select>, and a browser only jumps to an option whose text STARTS with
     what you type, so "Hartmann" found nothing: the record is filed as
     "Paul Hartmann (HARTMANN)". The finder box above the picker matches the
     start of ANY word of the company's name or of any alias the seed already
     holds (framework spellings, legal names, former names), after folding
     accents to plain letters so "Molnlycke" finds "Mölnlycke". It is prefix
     matching on whole words only, never fuzzy, so two different companies are
     never merged: each record keeps its own row. */
  var CM_FOLD = [
    ['ø', 'o'], ['Ø', 'O'], ['ß', 'ss'],
    ['æ', 'ae'], ['Æ', 'AE'], ['œ', 'oe'], ['Œ', 'OE'],
    ['đ', 'd'], ['Đ', 'D'], ['ł', 'l'], ['Ł', 'L'],
    ['ð', 'd'], ['Ð', 'D'], ['þ', 'th'], ['Þ', 'TH'],
    ['ı', 'i']
  ];
  function cmClean(x){
    var s = String(x == null ? '' : x), i;
    for (i = 0; i < CM_FOLD.length; i++) s = s.split(CM_FOLD[i][0]).join(CM_FOLD[i][1]);
    if (s.normalize) s = s.normalize('NFKD').replace(/[̀-ͯ]/g, '');
    return s.toLowerCase().replace(/[^a-z0-9]+/g, ' ').replace(/\s+/g, ' ').trim();
  }
  function cmWords(s){
    var seen = {}, out = [];
    [s.name].concat(s.aliases || []).forEach(function(n){
      cmClean(n).split(' ').forEach(function(w){ if (w && !seen[w]){ seen[w] = 1; out.push(w); } });
    });
    return out;
  }
  /* Every word the member typed must be the start of some word of the name or
     an alias. An empty query matches everything. */
  function companyMatches(s, query){
    var q = cmClean(query);
    if (!q) return true;
    var words = s._cmWords || (s._cmWords = cmWords(s));
    return q.split(' ').every(function(t){
      return words.some(function(w){ return w.indexOf(t) === 0; });
    });
  }
  /* True when the query is met by the company's own current name, not only by
     an alias. Name hits are listed first; a company found only through a
     former or legal name is listed under its own heading, so a firm that was
     once called "Smith & Nephew Personal Hygiene" is never mistaken for
     Smith+Nephew. */
  function companyNameMatches(s, query){
    return companyMatches({ name: s.name }, query);
  }
  /* company-match:end */

  /* How old is this profile? verifiedAt is written by the trust-profile refresh
     task each time it re-checks a trust against that trust's own board pages and
     current annual report. It is an ISO date; the Hub shows UK format. */
  function ukDate(iso){
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ''));
    return m ? (m[3] + '/' + m[2] + '/' + m[1]) : null;
  }
  function verifiedLine(tr){
    var d = ukDate(tr && tr.verifiedAt);
    if (d){
      return 'Re-verified on <strong>' + esc(d) + '</strong> against this trust&#8217;s own board pages and current annual report. '
        + 'People and procurement structure are re-checked on a rolling cycle, so treat anything named here as correct as at that date.';
    }
    /* No stamp yet. Say so: a profile with no date is not the same as a fresh
       one, and a rep about to use a named contact needs to know which it is. */
    return 'This profile has <strong>not yet been re-verified</strong> since it was first researched, so the people named in it '
      + 'may have moved on. It is queued for the rolling re-verification cycle, not skipped. Confirm any named contact before you use it.';
  }

  var AUD = {
    'Procurement / finance': { key:'finance', line:'Lead with money and value: what it saves now, the whole-life cost, and the capacity it frees. Tie it to the trust’s own cost and strategy priorities (from their annual report), and frame it as value-based procurement — save AND deliver value.' },
    'Clinical manager': { key:'manager', line:'Answer the rollout questions before they’re asked: how training is delivered, how you’d implement without disruption, change-management support, and the evidence it works at scale.' },
    'Clinical end-user': { key:'user', line:'Make it about the bedside: how easy it is to use, how it benefits the patient, and the time it saves the team. Offer trials, in-service training and peer evidence.' },
    'Sustainability lead': { key:'green', line:'Lead with carbon and net zero: reusable-vs-single-use whole-life impact, your Carbon Reduction Plan (Evergreen is scored at tender from Apr 2026), and packaging/energy. Frame value as patient, planet and public purse.' }
  };

  MOUNT.innerHTML = '<div style="font-family:Inter,system-ui,sans-serif;color:' + INK + ';padding:6px 0;">Loading meeting prep…</div>';
  Promise.all([
    fetch(IDX).then(function(r){return r.json();}),
    fetch(CFG).then(function(r){return r.json();}),
    fetch(SEED).then(function(r){return r.json();}).catch(function(){return {suppliers:[]};}),
    fetch(SPECMAP).then(function(r){return r.json();}).catch(function(){return null;}),
    fetch(PRODUCTS).then(function(r){return r.json();}).catch(function(){return null;}),
    fetchGated('trust-contacts').catch(function(){return null;}),
    fetch(PRESSURES).then(function(r){return r.json();}).catch(function(){return null;}),
    fetch(NHSSC).then(function(r){return r.json();}).catch(function(){return null;}),
    fetch(TRUSTJAG).then(function(r){return r.json();}).catch(function(){return null;}),
    fetch(PTYPES_URL).then(function(r){return r.json();}).catch(function(){return null;}),
    fetch(TRUSTBOARD).then(function(r){return r.json();}).catch(function(){return null;})
  ]).then(function(res){ render(res[0], res[1], res[2], res[3], res[4], res[5], res[6], res[7], res[8], res[9], res[10]); })
    .catch(function(){ MOUNT.innerHTML = '<div style="font-family:Inter,system-ui,sans-serif;color:#8a6d00;">Meeting prep is temporarily unavailable — please try again shortly.</div>'; });

  function render(index, cfg, seed, specMap, prodFile, contactFile, pressureFile, nhsscFile, jagFile, ptypeFile, boardFile){
    var BOARD_BY_CODE = {};
    ((boardFile && boardFile.items) || []).forEach(function(b){
      if (b.verifiedOn) (BOARD_BY_CODE[b.odsCode] = BOARD_BY_CODE[b.odsCode] || []).push(b);
    });
    var CONTACT_BY_CODE = (contactFile && contactFile.trusts) || {};
    var CONTACTS_ASOF = (contactFile && contactFile.asOf) || '';
    var PRESS_BY_CODE = (pressureFile && pressureFile.trusts) || {};
    var PRESS = pressureFile || null;
    var JAG = jagFile || null;
    var JAG_BY_CODE = {};
    if (JAG && JAG.trusts) JAG.trusts.forEach(function(t){ if (t.code) JAG_BY_CODE[t.code] = t; });
    /* Verified full ranges live in supplier-products.json, NOT in the seed —
       supplier-seed.json is declared human-owned and never-overwritten by
       build_supplier_index.py, and Lou's hand-written product names carry
       meaning the raw catalogue titles don't. So: a supplier present in the
       products file uses that verified, speciality-tagged range; a supplier
       absent from it falls back to the seed's curated list, untagged and
       therefore unfiltered. Lets the sweep expand one supplier at a time. */
    var PRODS = (prodFile && prodFile.suppliers) || null;
    function verifiedRangeFor(name){
      if (!PRODS || !name) return null;
      if (PRODS[name]) return PRODS[name];
      for (var k in PRODS){
        var al = PRODS[k].aliases || [];
        if (al.indexOf(name) !== -1) return PRODS[k];
      }
      return null;
    }
    /* Canonical speciality vocabulary. Three lists had drifted apart and were
       matched by exact string equality: the mapper's 30, this tool's 8, and 60
       free-text strings across the suppliers. The result was that 3 of the 8
       dropdown values matched NO supplier at all - returning an empty competitor
       list that read as "no competitors" rather than "lookup failed" - and 146
       of 188 suppliers were unreachable from any speciality.
       speciality-map.json reconciles all three onto the mapper's 30. Falls back
       to the old exact-match behaviour if the map cannot be loaded. */
    var CANON = (specMap && specMap.canonicalSpecialities) || null;
    var SMAP  = (specMap && specMap.supplierSpecialityMap) || null;
    var LABEL_TO_ID = {}; if (CANON) CANON.forEach(function(c){ LABEL_TO_ID[c.label] = c.id; });
    // A supplier string may map to SEVERAL canonical ids where it genuinely spans
    // both (e.g. "Respiratory / anaesthesia"), so a supplier is reachable from
    // either side of its real market rather than an arbitrary single pick.
    function canonIds(list){
      var out = {};
      (list || []).forEach(function(s){
        var m = SMAP && SMAP[s];
        if (m && m.to) m.to.forEach(function(id){ out[id] = 1; });
        else if (LABEL_TO_ID[s]) out[LABEL_TO_ID[s]] = 1;
      });
      /* Roll child specialities into their parent (e.g. Blood collection /
         phlebotomy is filed under Vascular access in the taxonomy, with its
         own buying stakeholder — see speciality-map.json's placementNote).
         Selecting the parent must also surface child-only suppliers, same as
         mst-logic.js's SPECS[].parent rollup for the Stakeholder Mapper —
         otherwise picking "Vascular access" here silently misses GBUK and
         anyone else who only sells blood collection. */
      if (CANON) CANON.forEach(function(c){
        if (c.parent && out[c.parent]) out[c.id] = 1;
      });
      return Object.keys(out);
    }
    /* A supplier's specialities and its product tags were unconnected, so a
       supplier could sell a whole category and still be unreachable from it —
       GBUK sells 9 blood collection lines but its seed specialities never say
       "blood collection", so it returned no competitors there. Deriving the
       extra specialities from the verified product tags fixes that without
       editing the curated seed. */
    function supplierSpecIds(s){
      var ids = canonIds(s && s.specialities);
      var v = verifiedRangeFor(s && s.name);
      if (v){
        var seen = {};
        ids.forEach(function(i){ seen[i] = 1; });
        (v.products || []).forEach(function(p){ if (p.s) seen[p.s] = 1; });
        ids = Object.keys(seen);
      }
      return ids;
    }
    function sharesSpeciality(a, bSupplier){
      if (!SMAP){
        var bl = (bSupplier && bSupplier.specialities) || [];
        return (a || []).some(function(x){ return bl.indexOf(x) !== -1; });
      }
      var A = canonIds(a), B = supplierSpecIds(bSupplier);
      return A.some(function(id){ return B.indexOf(id) !== -1; });
    }
    var suppliers = (index && index.suppliers) || [];
    var seedMap = {}; ((seed && seed.suppliers) || []).forEach(function(s){ seedMap[s.name] = s; });
    suppliers.forEach(function(s){ var sd = seedMap[s.name]; if (sd){ if (sd.voice) s.voice = sd.voice; if (sd.products && sd.products.length) s.products = sd.products; if (sd.frameworks && sd.frameworks.length) s.frameworks = sd.frameworks; if (sd.specialities && sd.specialities.length) s.specialities = sd.specialities; } });
    // Union in any curated seed supplier not yet in the index, so new suppliers show immediately (independent of the refresh cadence).
    var have = {}; suppliers.forEach(function(s){ have[s.name] = 1; });
    ((seed && seed.suppliers) || []).forEach(function(s){ if (!have[s.name]){ s.curated = true; suppliers.push(s); } });
    var curated = suppliers.filter(function(s){ return s.curated; }).sort(byName);
    var rest = suppliers.filter(function(s){ return !s.curated; }).sort(byName);
    function byName(a,b){ return (a.name||'').toLowerCase() < (b.name||'').toLowerCase() ? -1 : 1; }

    var wrap = el('div', 'font-family:Inter,system-ui,sans-serif;color:' + INK + ';');
    wrap.appendChild(el('div', 'text-transform:uppercase;letter-spacing:2px;font-size:11px;font-weight:700;color:#0B1C33;', 'Medical Sales Intelligence Hub'));
    wrap.appendChild(el('div', 'font-size:24px;font-weight:800;margin:2px 0 4px;', 'Help me prepare'));
    wrap.appendChild(el('div', 'font-size:14px;line-height:1.6;color:#4a5766;max-width:660px;margin-bottom:12px;', 'Pick the speciality, who you are, the trust and <strong>who you’re meeting</strong>. You get your competitors and how you stack up, the right angle for that person, the value case, and what to know about the trust — pulled from the whole Hub. Tick “early-stage” if you’re not on a product yet.'));

    var bar = el('div', 'display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;background:' + SOFT + ';border:1px solid ' + LINE + ';border-radius:10px;padding:12px;margin-bottom:14px;');
    /* SPECIALITY FIRST, THEN COMPANY (Lou, 11/08/2026). The bar used to open
       with every tracked supplier and ask for the speciality afterwards. A rep
       works the other way round, so speciality is asked first and the company
       list is cut to firms actually reachable from it — through the canonical
       map and the verified product tags, the same reconciliation the brief
       itself uses, so a lookup miss cannot masquerade as "nobody sells this". */
    var selCo = mkSelect('Your company', ['']);
    var coFind = el('input', 'padding:8px 10px;border:1px solid ' + LINE + ';border-radius:8px;font-size:14px;background:#fff;color:' + INK + ';');
    coFind.type = 'search';
    coFind.placeholder = 'Type any part of the name';
    coFind.setAttribute('aria-label', 'Find your company by any word of its name or a brand name');
    coFind.autocomplete = 'off';
    selCo.box.insertBefore(coFind, selCo.sel);
    function specIdOf(v){
      if (!v) return '';
      if (LABEL_TO_ID[v]) return LABEL_TO_ID[v];
      var viaMap = SMAP && SMAP[v] && SMAP[v].to && SMAP[v].to[0];
      return viaMap || v;
    }
    /* Child specialities roll up into the parent, same rule as fillProducts
       below: picking Vascular access must not drop a firm that only sells
       blood collection. */
    function wantedIds(spec){
      var want = specIdOf(spec);
      var kids = CANON ? CANON.filter(function(c){ return c.parent === want; }).map(function(c){ return c.id; }) : [];
      return [want].concat(kids);
    }
    function suppliersIn(spec){
      if (!spec) return suppliers.slice();
      var wanted = wantedIds(spec);
      return suppliers.filter(function(s){
        return supplierSpecIds(s).some(function(id){ return wanted.indexOf(id) !== -1; });
      });
    }
    function fillCompanies(){
      var spec = selSp.sel.value;
      var inSpec = suppliersIn(spec);
      var query = coFind.value;
      var scoped = inSpec.filter(function(s){ return companyMatches(s, query); });
      var byOwn = cmClean(query) ? scoped.filter(function(s){ return companyNameMatches(s, query); }) : scoped;
      var byAlias = cmClean(query) ? scoped.filter(function(s){ return byOwn.indexOf(s) === -1; }) : [];
      var cur = byOwn.filter(function(s){ return s.curated; }).sort(byName).map(nm);
      var oth = byOwn.filter(function(s){ return !s.curated; }).sort(byName).map(nm);
      var als = byAlias.slice().sort(byName).map(nm);
      var opts = [''].concat(cur)
        .concat(oth.length && cur.length ? ['— other suppliers —'] : [])
        .concat(oth)
        .concat(als.length ? ['\u00a7Also traded or registered under that name:'] : [])
        .concat(als);
      var keep = selCo.sel.value;
      selCo.sel.innerHTML = '';
      opts.forEach(function(o){
        var op = el('option');
        /* A leading section sign marks a heading row added with the company
           finder: shown without the marker, never selectable. */
        if (o.charAt(0) === '\u00a7'){ op.value = ''; op.textContent = o.slice(1); op.disabled = true; selCo.sel.appendChild(op); return; }
        op.value = (o.indexOf('—') === 0 ? '' : o);
        op.textContent = o || (scoped.length
          ? (cmClean(query) ? (scoped.length + ' matching, pick one') : '— choose —')
          : (cmClean(query) ? 'No company matches that name' : '— none indexed in this speciality —'));
        if (o.indexOf('—') === 0) op.disabled = true;
        selCo.sel.appendChild(op);
      });
      selCo.sel.value = (keep && cur.concat(oth).concat(als).indexOf(keep) !== -1) ? keep : '';
      /* One company answering to that name means the member has named their
         company: pick it for them. */
      if (cmClean(query)){
        if (byOwn.length === 1) selCo.sel.value = byOwn[0].name;
        else if (!byOwn.length && byAlias.length === 1) selCo.sel.value = byAlias[0].name;
      }
      var lbl = selCo.box.querySelector('label');
      if (lbl) lbl.textContent = spec
        ? ('Your company — ' + inSpec.length + ' in this speciality')
        : 'Your company';
      /* Losing the company must reset what hangs off it, or the product picker
         keeps offering the old firm's range under a new speciality. */
      if (selCo.sel.value !== keep) fillProducts();
    }
    coFind.addEventListener('input', function(){ fillCompanies(); });
    // Product picker. Was missing entirely — product could only reach the brief
    // via hand-off from Product Comparison, so anyone starting here had no way
    // to say what they sell. Repopulates whenever the company changes.
    var selPr = mkSelect('Product', ['']);
    function nk(x){ return String(x || '').toLowerCase().replace(/\s+/g, ' ').trim(); }
    var CACHE = {}; var cpx = (nhsscFile && nhsscFile.products) || {};
    for (var ck in cpx){ CACHE[nk(ck)] = cpx[ck]; }
    /* brand-lines:start
       SHARED WITH app/meeting-prep.js, BYTE FOR BYTE (30/09/2026). Product
       Comparison and Help me prepare must list a supplier's products the same
       way, so this block is carried identically in both files and
       test_hub_tools_demo_fixes.py fails if the two copies ever differ. Edit it
       in one file, copy it to the other. It reads nothing outside itself: the
       caller hands it the supplier record and the catalogue cache entry.
       splitSeedProduct() returns null when the seed product stands as it is,
       otherwise the pieces it becomes: one per NHS Supply Chain brand line of
       THIS supplier ({ name, items, line: true }), then any part of a grouped
       ";" term the catalogue returned nothing for ({ name, line: false }). */
    var SUPSTOP = { ltd:1, limited:1, uk:1, plc:1, llp:1, inc:1, co:1, the:1, and:1, of:1, group:1, healthcare:1, health:1, care:1, medical:1, international:1, products:1, europe:1, gmbh:1, company:1 };
    function supWords(x){
      return String(x || '').toLowerCase().replace(/\([^)]*\)/g, ' ').replace(/[^a-z0-9]+/g, ' ').split(' ')
        .filter(function(w){ return w.length > 1 && !SUPSTOP[w]; });
    }
    function lineIsSuppliers(item, s){
      var mine = {};
      [s.name].concat(s.aliases || []).forEach(function(n){ supWords(n).forEach(function(w){ mine[w] = 1; }); });
      return supWords(item && item.supplier).some(function(w){ return mine[w]; });
    }
    function firstWord(x){
      var w = String(x || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim().split(' ')[0] || '';
      return w.length >= 3 ? w : '';
    }
    function brandLines(entry, s){
      var groups = {}, order = [];
      ((entry && entry.items) || []).forEach(function(it){
        if (!it || !it.name || !lineIsSuppliers(it, s)) return;
        var key = String(it.name).toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
        if (!key) return;
        if (!groups[key]){ groups[key] = { name: it.name, items: [] }; order.push(key); }
        /* Keep the most capitalised spelling NHSSC uses for the line. */
        var caps = function(t){ return (String(t).match(/[A-Z]/g) || []).length; };
        if (caps(it.name) > caps(groups[key].name)) groups[key].name = it.name;
        groups[key].items.push(it);
      });
      return order.map(function(k){ return groups[k]; });
    }
    /* How many of this supplier's own seed entries start with each word. */
    function ownFirstWords(s){
      var ownFirst = {};
      (s.products || []).forEach(function(p){
        var n = typeof p === 'string' ? p : (p && (p.name || p.n));
        var w = firstWord(n);
        if (w) ownFirst[w] = (ownFirst[w] || 0) + 1;
      });
      return ownFirst;
    }
    function splitSeedProduct(name, entry, s, ownFirst){
      var lines = brandLines(entry, s);
      /* Split when the catalogue returned two or more brand lines, or one brand
         line for a term that names several products (";"). */
      if (!(lines.length >= 2 || (lines.length === 1 && String(name).indexOf(';') !== -1))) return null;
      var parts = [], covered = {};
      lines.forEach(function(g){
        covered[firstWord(g.name)] = 1;
        parts.push({ name: g.name, items: g.items, line: true });
      });
      /* The rest of the term, in its own words. Skipped where another of
         this supplier's own seed entries already starts with that word
         (HydroClean Advance, HydroTac), so the list is not doubled. */
      String(name).split(';').forEach(function(seg){
        seg = seg.trim();
        var w = firstWord(seg);
        if (!seg || !w || covered[w]) return;
        if (ownFirst[w] && firstWord(name) !== w) return;
        parts.push({ name: seg, line: false });
      });
      return parts;
    }
    /* brand-lines:end */
    /* A seed product that is really a grouped catalogue search term ("Cosmopor
       range (adhesive and film dressings)", "RespoSorb Silicone (super
       absorbent dressing)") is listed as the brand lines NHS Supply Chain holds
       for it, named as the catalogue names them, exactly as Product Comparison
       lists them, so the two tools offer the same products and a product handed
       over from Comparison is found here. Only the seed fallback is split: a
       verified range from supplier-products.json is already one entry per real
       product. Each name is listed once. */
    function splitSeed(co, list){
      var ownFirst = ownFirstWords(co), seen = {}, out = [];
      function push(n, sp){ if (!n || seen[nk(n)]) return; seen[nk(n)] = 1; out.push({ n: n, s: sp }); }
      list.forEach(function(p){
        var parts = splitSeedProduct(p.n, CACHE[nk(p.n)], co, ownFirst);
        if (!parts){ push(p.n, p.s); return; }
        /* Marked after the lines: a line can share the term's own name. */
        parts.forEach(function(g){ push(g.name, p.s); });
        seen[nk(p.n)] = 1;
      });
      return out;
    }
    /* A product entry is either a plain string (legacy, untagged) or
       {n:'name', s:'Speciality'} once it has been speciality-tagged. Normalising
       here lets tagging roll out supplier by supplier without a flag day - a
       supplier with tags filters correctly, one without still lists its range. */
    function normProducts(co){
      var verified = verifiedRangeFor(co && co.name);
      var list = verified ? verified.products : ((co && co.products) || []);
      var norm = list.map(function(p){
        return typeof p === 'string' ? { n: p, s: '' } : { n: p.n || p.name || '', s: p.s || p.speciality || '' };
      }).filter(function(p){ return p.n; });
      return (verified || !co) ? norm : splitSeed(co, norm);
    }
    function fillProducts(){
      var co = suppliers.filter(function(s){ return s.name === selCo.sel.value; })[0];
      var all = normProducts(co);
      var spec = selSp.sel.value;
      var tagged = all.filter(function(p){ return p.s; });
      // Only filter when this supplier actually has tags AND a speciality is chosen.
      // Otherwise showing a filtered-looking list would imply a scoping we can't do.
      // Compare on canonical id so a product tagged with an id, a canonical
      // label, or a legacy supplier string all resolve to the same speciality.
      function specId(v){
        if (!v) return '';
        if (LABEL_TO_ID[v]) return LABEL_TO_ID[v];
        var viaMap = SMAP && SMAP[v] && SMAP[v].to && SMAP[v].to[0];
        return viaMap || v;
      }
      var want = specId(spec);
      /* Sub-specialities. Blood collection sits UNDER vascular access — NHSSC,
         eClass, BD's own segments and GBUK's own catalogue all file it there —
         but it has a different buying centre (pathology/blood sciences), so it
         stays separately selectable. Picking the parent must therefore include
         the children, or a rep working vascular would miss half the category. */
      var kids = CANON ? CANON.filter(function(c){ return c.parent === want; })
                              .map(function(c){ return c.id; }) : [];
      var wanted = [want].concat(kids);
      var scoped = (spec && tagged.length)
        ? all.filter(function(p){ return wanted.indexOf(specId(p.s)) !== -1; })
        : all;
      var partial = spec && tagged.length && tagged.length < all.length;
      var keep = selPr.sel.value;
      selPr.sel.innerHTML = '';
      [''].concat(scoped.map(function(p){ return p.n; })).forEach(function(n){
        var op = el('option'); op.value = n;
        op.textContent = n || (!all.length ? '— pick your company first —'
          : (scoped.length ? '— choose —' : '— none listed for this speciality —'));
        selPr.sel.appendChild(op);
      });
      if (keep && scoped.some(function(p){ return p.n === keep; })) selPr.sel.value = keep;
      selPr.sel.disabled = !scoped.length;
      selPr.sel.style.background = scoped.length ? '#fff' : '#f4f2ee';
      // Be honest when the range is only part-tagged, rather than silently
      // presenting an incomplete list as if it were the whole speciality.
      var hint = document.getElementById('msh-prod-hint');
      if (hint) hint.textContent = partial
        ? 'Showing tagged products for this speciality; this supplier’s range is still being tagged.'
        : '';
    }
    selCo.sel.addEventListener('change', fillProducts);
    // Picking a product means you are not early-stage; keep the two in step.
    selPr.sel.addEventListener('change', function(){ if (selPr.sel.value) early.checked = false; });

    // Canonical 30 when the map is available, else the legacy 8 from prep-config.
    var SPEC_OPTS = CANON ? CANON.map(function(c){ return c.label; }) : (cfg.specialities || []);
    var selSp = mkSelect('Speciality', [''].concat(SPEC_OPTS));
    var profiledNames = (cfg.trusts || []).map(function(t){ return t.name; });
    // trustDirectory entries may be strings (legacy) or {n,code,town,postcode,kind} objects.
    var DIRMAP = {};
    var dirEntries = (cfg.trustDirectory || []).map(function(e){ return typeof e === 'string' ? { n: e } : e; })
      .filter(function(e){ return profiledNames.indexOf(e.n) === -1; });
    dirEntries.forEach(function(e){ DIRMAP[e.n] = e; });
    var hosp = dirEntries.filter(function(e){ return !e.kind || e.kind === 'Hospital / acute'; }).map(function(e){ return e.n; });
    var others = dirEntries.filter(function(e){ return e.kind && e.kind !== 'Hospital / acute'; }).map(function(e){ return e.n; });
    var selTr = mkSelect('Hospital / trust', ['']
      .concat(profiledNames.length ? ['— full Hub profile —'] : []).concat(profiledNames)
      .concat(hosp.length ? ['— hospital / acute trusts —'] : []).concat(hosp)
      .concat(others.length ? ['— community, mental health & ambulance —'] : []).concat(others)
      .concat(['Other / any trust']));
    var selAud = mkSelect('Who you’re meeting', ['', 'Procurement / finance', 'Clinical manager', 'Clinical end-user', 'Sustainability lead']);
    var earlyWrap = el('label', 'font-size:13px;color:#4a5766;display:flex;align-items:center;gap:6px;cursor:pointer;user-select:none;');
    var early = el('input'); early.type = 'checkbox';
    earlyWrap.appendChild(early); earlyWrap.appendChild(document.createTextNode('Early-stage (no product yet)'));
    var btn = el('button', 'background:#6B2A34 !important;color:#ffffff !important;border:0;border-radius:8px;padding:12px 24px;font-weight:800;font-size:15px;cursor:pointer;letter-spacing:.3px;box-shadow:0 1px 3px rgba(0,0,0,.15);', 'Prepare me');
    [selSp.box, selCo.box, selPr.box, selTr.box, selAud.box].forEach(function(b){ bar.appendChild(b); });
    // Changing speciality re-scopes the company list first, then the products
    // that hang off whichever company survives that cut.
    selSp.sel.addEventListener('change', function(){ fillCompanies(); fillProducts(); });
    var prodHint = el('div', 'font-size:11.5px;color:#8a6d00;margin-top:3px;line-height:1.4;');
    prodHint.id = 'msh-prod-hint';
    selPr.box.appendChild(prodHint);
    fillCompanies();
    fillProducts();
    var side = el('div', 'display:flex;flex-direction:column;gap:8px;'); side.appendChild(earlyWrap); side.appendChild(btn); bar.appendChild(side);
    wrap.appendChild(bar);
    function nm(s){ return s.name; }
    function mkSelect(label, opts){
      var box = el('div', 'display:flex;flex-direction:column;gap:4px;min-width:180px;flex:1;');
      box.appendChild(el('label', 'font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:#6b7684;', esc(label)));
      var sel = el('select', 'padding:9px 10px;border:1px solid ' + LINE + ';border-radius:8px;font-size:14px;background:#fff;color:' + INK + ';');
      opts.forEach(function(o){ var op = el('option'); op.value = (o.indexOf('—') === 0 ? '' : o); op.textContent = o || '— choose —'; if (o.indexOf('—') === 0) op.disabled = true; sel.appendChild(op); });
      box.appendChild(sel); return { box: box, sel: sel };
    }
    var out = el('div', 'margin-top:6px;'); out.id='msh-prep-out'; wrap.appendChild(out);
    MOUNT.innerHTML = ''; MOUNT.appendChild(wrap);

    // Hand-off from the Product Comparison tool: prefill the company and carry
    // the focus product into the brief.
    var focusProduct = '', focusEdge = '';
    var handNote = el('div', 'display:none;background:#edf5ee;border:1px solid #bcd9c7;border-radius:8px;padding:8px 12px;margin:-6px 0 12px;font-size:13px;color:#14432f;');
    wrap.insertBefore(handNote, out);
    function applyHandoff(ev){
      var h = (ev && ev.detail) || null;
      if (!h){ try { h = JSON.parse(localStorage.getItem('mshPrepHandoff') || 'null'); } catch(e){} }
      if (!h || !h.company || (Date.now() - (h.ts || 0)) > 600000) return;
      /* The company arrives from another tool, so it may sit outside whatever
         speciality is showing. Clear the speciality rather than drop the
         hand-off — arriving with the wrong company silently unset is worse
         than arriving unfiltered. */
      var opts = [].slice.call(selCo.sel.options).map(function(o){ return o.value; });
      if (opts.indexOf(h.company) === -1 && coFind.value){
        coFind.value = '';
        fillCompanies();
        opts = [].slice.call(selCo.sel.options).map(function(o){ return o.value; });
      }
      if (opts.indexOf(h.company) === -1 && selSp.sel.value){
        selSp.sel.value = '';
        fillCompanies();
        opts = [].slice.call(selCo.sel.options).map(function(o){ return o.value; });
      }
      if (opts.indexOf(h.company) !== -1) selCo.sel.value = h.company;
      focusProduct = h.product || '';
      focusEdge = h.edge || '';
      // Reflect the carried-over product in the picker so the two never disagree.
      fillProducts();
      if (focusProduct){
        var pOpts = [].slice.call(selPr.sel.options).map(function(o){ return o.value; });
        if (pOpts.indexOf(focusProduct) !== -1) selPr.sel.value = focusProduct;
        early.checked = false;
      }
      handNote.style.display = 'block';
      handNote.innerHTML = 'Carried over from Product Comparison: <strong>' + esc(focusProduct) + '</strong> (' + esc(h.company) + ') — pick the trust and who you&rsquo;re meeting, then <strong>Prepare me</strong>.';
    }
    window.addEventListener('msh-prep-handoff', applyHandoff);

    /* Last selections (07/12/2026): a rep prepares for the same company and
       speciality call after call. Kept in this browser only; a Product
       Comparison hand-off, applied afterwards, still wins. */
    function pick(sel, v){
      var ok = !!v && [].some.call(sel.options, function(o){ return o.value === v; });
      if (ok) sel.value = v;
      return ok;
    }
    function saveLast(){
      try {
        localStorage.setItem('mshPrepLast', JSON.stringify({ sp: selSp.sel.value, co: selCo.sel.value,
          pr: selPr.sel.value, tr: selTr.sel.value, aud: selAud.sel.value, early: early.checked }));
      } catch(e){}
    }
    (function restoreLast(){
      var l = null;
      try { l = JSON.parse(localStorage.getItem('mshPrepLast') || 'null'); } catch(e){}
      if (!l) return;
      if (pick(selSp.sel, l.sp)) fillCompanies();
      pick(selCo.sel, l.co);
      fillProducts();
      pick(selPr.sel, l.pr);
      pick(selTr.sel, l.tr);
      pick(selAud.sel, l.aud);
      early.checked = !!l.early;
    })();
    applyHandoff();

    /* ?prep_trust=CODE (07/12/2026): a trust name in the KOL finder links here.
       The link is the newest choice, so it wins over the remembered trust. An
       unknown code changes nothing. */
    (function trustFromLink(){
      var code = '';
      try { code = new URLSearchParams(location.search).get('prep_trust') || ''; } catch(e){}
      if (!code) return;
      var hit = (cfg.trusts || []).filter(function(t){ return t.code === code; })[0];
      var name = hit ? hit.name : (dirEntries.filter(function(e){ return e.code === code; })[0] || {}).n;
      pick(selTr.sel, name);
    })();

    function printPack(){
      var cmp = document.getElementById('msh-compare-out');
      var pk = window.open('', '_blank');
      if (!pk){ alert('Allow pop-ups to print the pack.'); return; }
      var today = new Date().toLocaleDateString('en-GB');
      pk.document.write('<!doctype html><html><head><title>Meeting pack — Medical Sales Intelligence Hub</title><style>'
        + 'body{font-family:Georgia,"Times New Roman",serif;color:#111;margin:24px;line-height:1.5;}'
        + 'h1{font-size:20px;margin:0 0 2px;} .sub{color:#555;font-size:12px;margin-bottom:18px;}'
        + 'img{max-width:70px;height:auto;} table{border-collapse:collapse;} td,th{border-bottom:1px solid #ccc;padding:4px 8px;font-size:11px;text-align:left;}'
        + 'a{color:#111;text-decoration:none;} button,input,select,datalist{display:none!important;}'
        + '.pagebreak{page-break-before:always;} div{max-width:100%;}'
        + '@media print{ a[href]:after{content:"";} }'
        + '</style></head><body>'
        + '<h1>Meeting pack — Medical Sales Intelligence Hub</h1>'
        + '<div class="sub">Prepared ' + today + ' · Product information from the suppliers\u2019 own websites and the NHS Supply Chain catalogue · Verify framework/status at source before quoting.</div>'
        + (cmp && cmp.innerHTML ? '<h2 style="font-size:15px;">Product comparison &amp; the case for switching</h2>' + cmp.innerHTML + '<div class="pagebreak"></div>' : '')
        + '<h2 style="font-size:15px;">Meeting brief</h2>' + out.innerHTML
        + '</body></html>');
      pk.document.close();
      setTimeout(function(){ pk.print(); }, 600);
    }
    btn.addEventListener('click', function(){
      saveLast();
      // An explicitly chosen product wins over a stale Product Comparison hand-off.
      if (selPr.sel.value){ focusProduct = selPr.sel.value; focusEdge = ''; }
      var co = suppliers.filter(function(s){ return s.name === selCo.sel.value; })[0];
      var tr = (cfg.trusts || []).filter(function(t){ return t.name === selTr.sel.value; })[0];
      out.innerHTML = brief(co, selCo.sel.value, selSp.sel.value, tr, selTr.sel.value, selAud.sel.value, early.checked, suppliers, cfg);
      if (out.textContent && out.textContent.indexOf('Pick your company') === -1){
        var pb = el('button', 'background:#20303f !important;color:#ffffff !important;border:0;border-radius:8px;padding:10px 18px;font-weight:800;font-size:13.5px;cursor:pointer;margin:0 0 12px;box-shadow:0 1px 3px rgba(0,0,0,.15);', 'Print / download the full meeting pack');
        pb.addEventListener('click', printPack);
        /* Copy the brief as plain text (07/12/2026): reps paste call prep into a
           CRM note or an email to themselves far more often than they print. */
        var cb = el('button', 'background:#ffffff !important;color:#20303f !important;border:1px solid #20303f;border-radius:8px;padding:9px 16px;font-weight:800;font-size:13.5px;cursor:pointer;margin:0 0 12px 8px;', 'Copy brief as text');
        cb.addEventListener('click', function(){
          var txt = briefText();
          function done(){ cb.textContent = 'Copied ✓'; setTimeout(function(){ cb.textContent = 'Copy brief as text'; }, 1800); }
          if (navigator.clipboard && navigator.clipboard.writeText){ navigator.clipboard.writeText(txt).then(done, function(){ fallbackCopy(txt); done(); }); }
          else { fallbackCopy(txt); done(); }
        });
        out.insertBefore(cb, out.firstChild);
        out.insertBefore(pb, out.firstChild);
      }
      out.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });

    /* Plain-text version of the brief on screen: the buttons, LinkedIn search
       shortcuts and "verified source" link labels are dropped, everything else
       is kept in reading order with the date it was prepared. */
    function briefText(){
      /* innerText needs layout, so it is read from the live brief with the
         dropped elements hidden for that moment, not from a detached clone
         (which would lose every line break). */
      var hide = Array.prototype.slice.call(out.querySelectorAll('button,a[href*="linkedin.com/search"]'));
      var was = hide.map(function(n){ var d = n.style.display; n.style.display = 'none'; return d; });
      var body = (out.innerText || out.textContent || '');
      hide.forEach(function(n, i){ n.style.display = was[i]; });
      body = body.replace(/ company report ↗/g, '').replace(/\n{3,}/g, '\n\n').trim();
      return body + '\n\nPrepared ' + new Date().toLocaleDateString('en-GB') + ' from the Medical Sales Intelligence Hub. Verify framework and status at source before quoting.';
    }
    function fallbackCopy(txt){
      var ta = document.createElement('textarea'); ta.value = txt; ta.style.cssText = 'position:fixed;left:-9999px;top:0;';
      document.body.appendChild(ta); ta.select(); try { document.execCommand('copy'); } catch(e){}
      document.body.removeChild(ta);
    }
    function panel(title, bodyHtml, accent){
      return '<div style="background:' + PANEL + ';border:1px solid ' + LINE + ';border-left:3px solid ' + (accent||GOLD) + ';border-radius:10px;padding:14px 16px;margin:10px 0;">'
        + '<div style="font-size:15px;font-weight:800;color:' + INK + ';margin-bottom:6px;">' + title + '</div>'
        + '<div style="font-size:14px;line-height:1.65;color:#39424d;">' + bodyHtml + '</div></div>';
    }
    function li(items){ return '<ul style="margin:4px 0 0;padding-left:18px;">' + items.map(function(i){ return '<li style="margin:3px 0;">' + i + '</li>'; }).join('') + '</ul>'; }
    /* Real paths, not ?page_id= numbers (20/11/2026). page_id=678 (the old
       Framework Hub) no longer exists, and Compare, the Value Case Calculator
       and the Stakeholder Mapper all live on one Tools page (1109), so three
       differently named links all landed on its top. Each now opens its own
       tab or section on that page. */
    var HUBP = '/medical-sales-hub/';
    var LINKS = {
      compare: HUBP + 'med-sales-tools/#view-compare',
      calc: HUBP + 'med-sales-tools/#tab-calc',
      mapper: HUBP + 'med-sales-tools/#sec-map',
      suppliers: HUBP + 'suppliers/',
      frameworks: HUBP + 'tender-history/',
      livedesk: HUBP
    };
    function link(text, key){ return '<a href="' + (LINKS[key] || HUBP) + '" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;">' + text + '</a>'; }
    // One-click LinkedIn lookups: the tool builds the exact people-search and
    // recent-posts search and opens them in the rep's own logged-in LinkedIn.
    // (LinkedIn blocks server-side scraping, so deep links are the robust route.)
    function trustShort(name){ return String(name || '').replace(/ NHS Foundation Trust| NHS Trust/gi, '').trim(); }
    function roleCore(role){ return String(role || '').split('/')[0].split('(')[0].trim(); }
    function liBtn(text, url){ return '<a href="' + url + '" target="_blank" rel="noopener" style="display:inline-block;background:#0a66c2;color:#fff;border-radius:99px;padding:3px 12px;font-size:11.5px;font-weight:700;text-decoration:none;margin:3px 6px 0 0;">' + text + ' &#8599;</a>'; }
    function liPeopleUrl(role, trust){ return 'https://www.linkedin.com/search/results/people/?keywords=' + encodeURIComponent('"' + trustShort(trust) + '" ' + roleCore(role)); }
    function liPostsUrl(role, trust){ return 'https://www.linkedin.com/search/results/content/?keywords=' + encodeURIComponent('"' + trustShort(trust) + '" ' + roleCore(role)) + '&sortBy=%22date_posted%22'; }

    function num(n){ return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
    function gbp(n){
      if (n == null || n === 0) return null;
      if (n >= 1e6) return '£' + (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + 'm';
      if (n >= 1e3) return '£' + Math.round(n / 1e3) + 'k';
      return '£' + num(n);
    }
    function srcLink(key, text){
      var s = PRESS && PRESS.sources && PRESS.sources[key];
      if (!s) return '';
      return ' <a href="' + esc(s.url) + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-size:11px;font-weight:600;">' + esc(text || 'source') + ' &#8599;</a>';
    }

    /* THE TRUST'S OWN OPERATING PRESSURE — published figures, copied not derived.
       Every line is the publisher's own number with the period it covers and a
       link to the publisher. Nothing is ranked, scored or compared against
       another trust: a rep needs the trust's real position to open a credible
       conversation, and an invented league position would be exactly the kind
       of computed claim root rule 14 makes us justify. Trusts the publishers
       do not cover (community, mental health, ambulance, and any acute the RTT
       return missed) get no panel at all — an honest empty state. */
    function pressurePanel(code, sp){
      var p = code && PRESS_BY_CODE[code];
      var noRtt = code && PRESS && PRESS.rttNotSubmitted && PRESS.rttNotSubmitted[code];
      if (!p && noRtt){
        var perN = (PRESS && PRESS.periods && PRESS.periods.rtt) || 'the latest period';
        return panel('Where the pressure is — their own published figures',
          'This trust filed no referral to treatment (RTT) return for <strong>' + esc(perN) + '</strong>, so NHS England publishes no waiting-list figure for it this month '
          + '(it estimates the trust in its missing-data adjustments; the Hub does not show estimates).' + srcLink('rtt', 'NHS England'), '#6B2A34');
      }
      if (!p) return '';
      var per = (PRESS && PRESS.periods) || {};
      var rows = [];
      if (p.wl) rows.push('<strong>' + num(p.wl) + '</strong> people on the waiting list'
        + (p.pct18 != null ? ', <strong>' + p.pct18 + '%</strong> of them within 18 weeks (the standard is 92%)' : '')
        + (per.rtt ? ' <span style="color:#6f6b5e;font-size:11.5px;">RTT ' + esc(per.rtt) + '</span>' : '')
        + srcLink('rtt', 'NHS England'));
      if (p.w52) rows.push('<strong>' + num(p.w52) + '</strong> waiting 52+ weeks'
        + (p.w65 ? ', ' + num(p.w65) + ' over 65 weeks' : '')
        + (p.w78 ? ', ' + num(p.w78) + ' over 78 weeks' : '')
        + ' — long waiters are what the executive team is judged on');
      if (p.med != null) rows.push('Median wait <strong>' + p.med + ' weeks</strong> across all specialities');
      /* The feed stores the CQC rating as a code — G, RI, O, I. A rep reading
         "CQC rated RI" has to go and look it up, and the one who guesses will
         guess wrong in the room. Unknown codes pass through as themselves
         rather than being mapped to a plausible-looking word. */
      var CQC = { G: 'Good', RI: 'Requires improvement', O: 'Outstanding', I: 'Inadequate' };
      if (p.cqc) rows.push('CQC rated <strong>' + esc(CQC[p.cqc] || p.cqc) + '</strong> overall'
        + (per.cqc ? ' <span style="color:#6f6b5e;font-size:11.5px;">as at ' + esc(per.cqc) + '</span>' : '')
        + srcLink('cqc', 'CQC'));
      if (p.seg) rows.push('NHS Oversight Framework <strong>segment ' + p.seg + '</strong> of 4'
        + (p.seg >= 3 ? ' — under formal support, so savings and capacity land hard' : '')
        + srcLink('seg', 'NHS England'));
      if (p.ne) rows.push('<strong>' + p.ne + '</strong> Never Event' + (p.ne === 1 ? '' : 's')
        + (per.neverEvents ? ' (' + esc(per.neverEvents) + ')' : '') + srcLink('ne', 'NHS England'));
      if (p.cdi) rows.push('<strong>' + num(p.cdi) + '</strong> hospital-onset C. difficile cases'
        + (per.cdiff ? ' (' + esc(per.cdiff) + ')' : '') + srcLink('cdi', 'UKHSA'));
      if (p.backlogHi) rows.push('<strong>' + gbp(p.backlogHi) + '</strong> of high-risk backlog maintenance'
        + (p.backlogTot ? ' out of ' + gbp(p.backlogTot) + ' total' : '')
        + (per.eric ? ' (ERIC ' + esc(per.eric) + ')' : '') + srcLink('eric', 'NHS Digital'));
      if (!rows.length) return '';

      // Speciality medians. Shown whole so the rep can see where this trust
      // hurts most, with their own speciality called out when the RTT
      // treatment function is the one they sell into.
      var spx = '';
      if (p.spec && Object.keys(p.spec).length){
        /* The Hub's canonical speciality list and NHS England's RTT treatment
           functions are two different vocabularies — "Orthopaedics and trauma"
           against "Trauma & Orthopaedics", "Continence / Urology" against
           "Urology". Matching them on substring finds almost nothing, and the
           rep's own speciality silently never gets called out. So the overlap
           is written down. Only genuine equivalents are listed: a Hub
           speciality with no RTT treatment function (vascular access, wound
           care, infection prevention) is simply absent, because pointing a rep
           at a neighbouring speciality's waiting time would be inventing a
           number for them. */
        var RTT_FOR = {
          'Orthopaedics and trauma': 'Trauma & Orthopaedics',
          'Continence / Urology': 'Urology',
          'Endourology and stone management': 'Urology',
          'Theatres / surgical': 'General Surgery',
          'Dermatology and skin health': 'Dermatology',
          "Women's health and maternity": 'Gynaecology',
          'Cardiology': 'Cardiology',
          'ENT': 'ENT (Ear, Nose & Throat)',
          'Audiology and hearing': 'ENT (Ear, Nose & Throat)',
          'Ophthalmology': 'Ophthalmology'
        };
        var mine = RTT_FOR[sp] || null;
        var keys = Object.keys(p.spec).sort(function(a, b){ return p.spec[b] - p.spec[a]; });
        spx = '<div style="margin-top:10px;font-weight:700;">Median wait by speciality (weeks) — longest first:</div>'
          + '<div style="font-size:13px;line-height:1.8;color:#39424d;margin-top:2px;">'
          + keys.map(function(k){
              var hit = mine && k === mine;
              return '<span style="display:inline-block;background:' + SOFT + ';border:1px solid ' + LINE
                + ';border-radius:99px;padding:2px 10px;margin:0 6px 4px 0;white-space:nowrap;'
                + (hit ? 'font-weight:800;color:' + INK + ';border-color:' + GOLD + ';' : '') + '">'
                + esc(k) + ' <strong>' + p.spec[k] + '</strong>' + (hit ? ' &#9664; yours' : '') + '</span>';
            }).join('')
          + '</div>';
      }
      return panel('Where the pressure is — their own published figures', li(rows) + spx
        + '<div style="margin-top:8px;font-size:12px;color:#6f6b5e;">Each figure is the publisher’s own, copied unchanged and dated above. Nothing here is estimated or ranked. Open the source before you quote it in the room.</div>',
        '#6B2A34');
    }

    /* JAG ENDOSCOPY ACCREDITATION — the register's own word, service by service.
       Added 16/11/2026. A row on JAG's participating services register is one
       SERVICE, not one trust: a trust can run several and hold a different status
       on each, so this panel lists them and never collapses them into one badge
       for the organisation. Every status is JAG's word, copied unchanged; nothing
       is scored, ranked or restated as a pass or a failure, and "undergoing
       self-assessment or not assessed" is shown as exactly that rather than as a
       gap to sell into.

       A trust the register does not name gets no panel. That is deliberate and
       the file says why: absence from the register is a fact about the register
       on the day it was read, not a finding about the trust. The register has no
       feed and no publication date, so the read date is the only date there is. */
    function jagPanel(code){
      var t = code && JAG_BY_CODE[code];
      if (!t || !t.jagServices || !t.jagServices.length) return '';
      var ACC = 'Accredited';
      var rows = t.jagServices.map(function(s){
        var accredited = s.status === ACC;
        return '<strong>' + esc(s.service) + '</strong> — <span style="font-weight:700;color:'
          + (accredited ? '#2E6B3E' : '#8a6d00') + ';">' + esc(s.status) + '</span>'
          + (s.sites && s.sites.length
              ? '<br><span style="color:#6b7684;font-size:12.5px;">' + esc(s.sites.join(', ')) + '</span>'
              : '')
          + '<span style="color:#6b7684;font-size:12.5px;">'
          + (s.sector ? (s.sites && s.sites.length ? ' · ' : '<br>') + esc(s.sector) : '')
          + (s.adultPaediatric && s.adultPaediatric !== 'Not set' ? ' · ' + esc(s.adultPaediatric) : '')
          + '</span>';
      });
      var head = t.services + (t.services === 1 ? ' endoscopy service' : ' endoscopy services')
        + ' on the register, ' + t.accredited + ' accredited';
      var src = (JAG && JAG.sourceUrl)
        ? ' <a href="' + esc(JAG.sourceUrl) + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-size:11px;font-weight:600;">JAG register &#8599;</a>'
        : '';
      return panel('JAG endoscopy accreditation — the register\u2019s own word',
        '<div style="font-size:12.5px;color:#39424d;margin-bottom:4px;">' + esc(head) + '.</div>'
        + li(rows)
        + '<div style="margin-top:8px;font-size:12px;color:#6f6b5e;">A row is one service, not the '
        + 'trust: a trust running several can hold a different status on each, and every status '
        + 'above is JAG\u2019s own word, copied unchanged. The register has no feed and no '
        + 'publication date, so a status changes on the page when it changes'
        + (JAG && JAG.dataAsOf ? '; this reading is as at ' + esc(JAG.dataAsOf) : '') + '.'
        + src + '</div>',
        '#2E5E6B');
    }

    /* WHO ACTUALLY BUYS HERE — named people, from Find a Tender.
       Framed exactly as the Stakeholder Mapper frames them: each person was
       published as the enquiry contact for the notice shown. That is a real,
       checkable fact and a genuine reason to make contact. It is NOT a job
       title, a remit or a seniority claim, and this panel must never imply
       one — the 145-false-job-changes incident is what root rule 13 was
       written after. */
    /* SPECIALITY FIRST (20/11/2026). The panel used to show the six most recent
       names at the trust whatever the speciality, so a urology rep at Liverpool
       was handed the contact for a dental hospital heating tender. Each contact
       carries notice_tags.py's tags for the NOTICE TITLE it came from (spec:
       speciality ids; cls: clinical / nonclinical / unclear), the same tags the
       Stakeholder Mapper sorts on. The brief now lists only names from notices
       whose title matches the chosen speciality; failing that, names from other
       clinical notices, labelled as such. Names from non-clinical or untagged
       notices are not listed here, and the panel says how many there are and
       that the Mapper holds them all: an untagged title is usually a coded one,
       not a verdict on the person. With no speciality chosen, or a contact file
       that carries no tags, it behaves as before. */
    function contactsPanel(code, trName, sp){
      var all = (code && CONTACT_BY_CODE[code]) || [];
      if (!all.length) return '';
      var tagged = all.some(function(c){ return c.spec || c.cls; });
      var keys = sp ? wantedIds(sp) : [];
      var mine = [], clin = [];
      all.forEach(function(c){
        if ((c.spec || []).some(function(t){ return keys.indexOf(t) !== -1; })) mine.push(c);
        else if (c.cls === 'clinical') clin.push(c);
      });
      /* No "other clinical" fallback (live check 20/11/2026): the tagger files
         a dental-hospital HEATING tender as clinical on the word "Dental", so
         the fallback put it back in a urology brief. Speciality match or none. */
      var mode = (!sp || !tagged) ? 'all' : (mine.length ? 'mine' : 'none');
      var list = mode === 'all' ? all : (mode === 'mine' ? mine : clin);
      var hidden = all.length - list.length;
      var hiddenNote = hidden > 0
        ? num(hidden) + ' more name' + (hidden === 1 ? '' : 's') + ' on file for this trust came from notices whose titles do not match '
          + (mode === 'mine' ? esc(sp) : 'a clinical product') + ' (estates, IT, legal and the like, or short coded titles). All of them are in the ' + link('Stakeholder Mapper', 'mapper') + '. '
        : '';
      if (mode === 'none'){
        return panel('Who to contact — named on this trust’s own tender notices',
          'None of the ' + num(all.length) + ' names on file for this trust was published on a notice whose title matches ' + esc(sp)
          + ', so none is listed here. All of them, with the notice each came from, are in the ' + link('Stakeholder Mapper', 'mapper') + '.'
          + '<div style="margin-top:6px;font-size:12px;color:#6f6b5e;">Source: Find a Tender, Open Government Licence v3' + (CONTACTS_ASOF ? ', index as at ' + esc(CONTACTS_ASOF) : '') + '.</div>',
          '#2E6B3E');
      }
      var sorted = list.slice().sort(function(a, b){
        return String(b.last || '').localeCompare(String(a.last || '')) || (b.n || 0) - (a.n || 0);
      });
      var show = sorted.slice(0, 6);
      var rows = show.map(function(c){
        var b = '<strong>' + esc(c.name) + '</strong>'
          + (c.email ? ' — <a href="mailto:' + esc(c.email) + '" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;">' + esc(c.email) + '</a>' : '')
          + (c.tel ? ' · ' + esc(c.tel) : '')
          + '<br><span style="color:#6b7684;font-size:12.5px;">Named on “' + esc(c.notice || 'a procurement notice') + '”'
          + (c.last ? ', most recent ' + esc(c.last) : '')
          + (c.n > 1 ? ' · ' + c.n + ' notices' : '') + '</span><br>'
          + liBtn('Find them on LinkedIn', 'https://www.linkedin.com/search/results/people/?keywords='
              + encodeURIComponent('"' + c.name + '" ' + trustShort(trName)));
        return b;
      });
      var lead = mode === 'mine' ? 'Named on notices whose titles match ' + esc(sp) + ':'
        : (mode === 'clin' ? 'No notice title here matches ' + esc(sp) + ', so these are names from this trust&#8217;s other clinical notices:' : '');
      return panel('Who to contact — named on this trust’s own tender notices',
        (lead ? '<div style="font-size:12.5px;color:#39424d;margin-bottom:2px;">' + lead + '</div>' : '')
        + li(rows)
        + '<div style="margin-top:8px;font-size:12.5px;color:#39424d;">Each name was published as the enquiry contact for the notice shown — <strong>that notice is your reason to make contact</strong>. It is not a job title, and no seniority should be read into it.</div>'
        + '<div style="margin-top:6px;font-size:12px;color:#6f6b5e;">'
        + hiddenNote
        + (mode === 'all' && sorted.length > show.length ? num(sorted.length) + ' named contacts on file for this trust — the full list, tagged by what they buy, is in the ' + link('Stakeholder Mapper', 'mapper') + '. ' : (hiddenNote ? '' : 'Full list and notice tagging in the ' + link('Stakeholder Mapper', 'mapper') + '. '))
        + 'Source: Find a Tender, Open Government Licence v3' + (CONTACTS_ASOF ? ', index as at ' + esc(CONTACTS_ASOF) : '') + '.</div>',
        '#2E6B3E');
    }

    /* COMPETITORS, RANKED BY RELEVANCE (20/11/2026). The list used to be every
       supplier sharing the speciality, curated first, then alphabetical, cut at
       eight: a Coloplast continence rep got Abena to B. Braun and nothing after
       "B", with emollients (Aspire), sacral neuromodulation (Axonics) and
       B. Braun's cannulas listed as rivals. A rival is now ranked on evidence
       the Hub already holds, in this order:
         1. sharing a framework with your company that belongs to this
            speciality. A framework "belongs" when at least 40% of the
            suppliers on it are filed under the speciality, counted from the
            supplier index itself, so Urology and Bowel Management counts for
            continence and Advanced Wound Care does not;
         2. selling the same KIND of product, read from product names against
            data/product-types.json, the Hub's one product-type vocabulary.
       A supplier with neither is not shown as a rival. Each row says why it is
       there, and only the products that overlap with yours are listed. When
       your own company has no framework or typed product to compare on, the
       list falls back to suppliers in the speciality, most products first,
       and says so. */
    var PTYPES = (ptypeFile && ptypeFile.types) || [];
    var PT_ALIAS = { 'isc': 'intermittent catheter', 'intermittent': 'intermittent catheter', 'foley': 'indwelling catheter',
      'external catheter': 'sheath', 'sheath': 'sheath', 'urine bag': 'drainage',
      'leg bag': 'drainage', 'pads': 'incontinence pad', 'pants': 'pull up pants', 'irrigation': 'irrigation' };
    function kindsOf(name){
      var t = ' ' + String(name || '').toLowerCase() + ' ', out = {};
      PTYPES.forEach(function(k){ if (k.trim().length <= 4 ? new RegExp('\\b' + k.trim() + 's?\\b').test(t) : t.indexOf(k) !== -1) out[(ptypeFile.type_alias && ptypeFile.type_alias[k]) || k.trim()] = 1; });
      Object.keys(PT_ALIAS).forEach(function(k){ if (new RegExp('\\b' + k + '\\b').test(t)) out[PT_ALIAS[k]] = 1; });
      return out;
    }
    function prodName(p){ return typeof p === 'string' ? p : (p && (p.n || p.name)) || ''; }
    function fwKey(n){
      return String(n || '').replace(/^\s*(NHS Supply Chain|NHSSC|NHS SBS|NHS England)\s*[—–-]\s*/i, '')
        .replace(/\([^)]*\)/g, ' ').replace(/&/g, ' and ').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
    }
    function fwKeys(s){
      var o = {}; ((s && s.frameworks) || []).forEach(function(f){ var k = fwKey(f && f.name); if (k) o[k] = f.name; });
      return o;
    }
    var FW_SHARE_CACHE = {};
    function fwShare(sp){
      if (FW_SHARE_CACHE[sp]) return FW_SHARE_CACHE[sp];
      var inSp = {}, tot = {}, wanted = wantedIds(sp);
      suppliers.forEach(function(s){
        var ks = fwKeys(s), hit = supplierSpecIds(s).some(function(id){ return wanted.indexOf(id) !== -1; });
        Object.keys(ks).forEach(function(k){ tot[k] = (tot[k] || 0) + 1; if (hit) inSp[k] = (inSp[k] || 0) + 1; });
      });
      var share = {};
      Object.keys(tot).forEach(function(k){ share[k] = tot[k] >= 3 ? (inSp[k] || 0) / tot[k] : 0; });
      return (FW_SHARE_CACHE[sp] = share);
    }
    /* The same test for a KIND of product: "wound" belongs to wound care, not
       continence, even though Coloplast and Convatec sell both; "catheter" on
       its own spans vascular and continence, so it counts only where the
       speciality's suppliers dominate it. Read from the curated product names. */
    var KIND_SHARE_CACHE = {};
    function kindShare(sp){
      if (KIND_SHARE_CACHE[sp]) return KIND_SHARE_CACHE[sp];
      var inSp = {}, tot = {}, wanted = wantedIds(sp);
      suppliers.forEach(function(s){
        var ks = {}; repProducts(s).forEach(function(n){ var k = kindsOf(n); for (var x in k) ks[x] = 1; });
        var hit = supplierSpecIds(s).some(function(id){ return wanted.indexOf(id) !== -1; });
        Object.keys(ks).forEach(function(k){ tot[k] = (tot[k] || 0) + 1; if (hit) inSp[k] = (inSp[k] || 0) + 1; });
      });
      var share = {};
      Object.keys(tot).forEach(function(k){ share[k] = tot[k] >= 2 ? (inSp[k] || 0) / tot[k] : 0; });
      return (KIND_SHARE_CACHE[sp] = share);
    }
    /* The names a rep recognises: the curated seed list where there is one
       (Lou's own wording, e.g. "LoFric (hydrophilic ISC)"), else the verified
       range. */
    function repProducts(s){
      var cur = ((s && s.products) || []).map(prodName).filter(Boolean);
      return cur.length ? cur : normProducts(s).map(function(p){ return p.n; });
    }
    function competitors(co, sp, all){
      var specs = sp ? [sp] : ((co && co.specialities) || []);
      if (!specs.length || !co) return { list: [], basis: 'none', total: 0 };
      var share = sp ? fwShare(sp) : {};
      var myFw = fwKeys(co), mySpecFw = Object.keys(myFw).filter(function(k){ return (share[k] || 0) >= 0.4; });
      /* Only kinds that belong to the speciality count (kindShare), so BD's
         midline catheters or Convatec's Aquacel do not make either a
         continence rival on the strength of a shared word. */
      var kShare = sp ? kindShare(sp) : null;
      var myKinds = {};
      repProducts(co).forEach(function(n){ var k = kindsOf(n); for (var x in k) if (!kShare || (kShare[x] || 0) >= 0.5) myKinds[x] = 1; });
      var hasBasis = mySpecFw.length || Object.keys(myKinds).length;
      var seen = {}, out = [];
      all.forEach(function(s){
        if (s.name === co.name || seen[s.name] || !sharesSpeciality(specs, s)) return;
        seen[s.name] = 1;
        var theirFw = fwKeys(s);
        var sharedFw = mySpecFw.filter(function(k){ return theirFw[k]; });
        var prods = repProducts(s);
        var kindsHit = {};
        var overlap = prods.filter(function(n){ var k = kindsOf(n), hit = false; for (var x in k) if (myKinds[x]){ kindsHit[x] = 1; hit = true; } return hit; });
        var score = sharedFw.reduce(function(a, k){ return a + 10 * share[k]; }, 0) + 3 * Math.min(Object.keys(kindsHit).length, 4)
          + (s.curated ? 1 : 0) + Math.min(prods.length, 10) / 100;
        if (hasBasis && !sharedFw.length && !overlap.length) return;
        out.push({ s: s, score: score, fw: sharedFw.map(function(k){ return myFw[k].replace(/^\s*NHS Supply Chain\s*[—–-]\s*/i, '').replace(/\s*\([^)]*\)\s*$/, ''); }),
          prods: hasBasis ? overlap : prods });
      });
      out.sort(function(a, b){ return b.score - a.score || (a.s.name < b.s.name ? -1 : 1); });
      return { list: out.slice(0, 8), basis: hasBasis ? 'evidence' : 'speciality', total: out.length };
    }

    function brief(co, coName, sp, tr, trName, aud, isEarly, all, cfg){
      if (!coName){ return '<div style="color:#8a6d00;font-size:14px;padding:8px 0;">Pick your company to start (add speciality, trust and who you’re meeting for a sharper brief).</div>'; }
      var head = esc(coName) + (sp ? ' · ' + esc(sp) : '') + (trName ? ' · ' + esc(trName) : '') + (aud ? ' · ' + esc(aud) : '') + (isEarly ? ' · early-stage' : '');
      var h = '<div style="font-size:13px;color:#6b7684;margin:6px 0 2px;">Prep brief — ' + head + '</div>';
      var v = co && co.voice;
      if (v){ h += panel('How you sell', '<strong>Your angle: ' + esc(v.angle) + '.</strong> ' + esc(v.line)); }

      // Audience-tailored angle
      if (aud && AUD[aud]){ h += panel('The angle for ' + esc(aud), AUD[aud].line, '#6b7684'); }

      if (focusProduct){
        h += panel('Your focus product today', '<strong>' + esc(focusProduct) + '</strong>' + (focusEdge ? ' — <strong>your edge: ' + esc(focusEdge) + '</strong>. Lead with the edge; the like-for-like comparison (one scroll up) makes the switch low-risk.' : ' — the full like-for-like comparison, live NHS Supply Chain codes and the case for switching are one scroll up in the Product Comparison.'), '#2E6B3E');
      }

      // Competitors & how you stack up
      if (!isEarly){
        var cr = competitors(co, sp, all), comp = cr.list;
        if (comp.length){
          var rows = comp.map(function(c){
            var pr = c.prods.slice(0, 3).map(esc).join(', ');
            var why = c.fw.length ? 'Also on ' + c.fw.slice(0, 3).map(esc).join(', ') + (c.fw.length > 3 ? ' and ' + (c.fw.length - 3) + ' more of your frameworks' : '') : '';
            /* Each rival opens its own Company Intelligence report (07/12/2026),
               which resolves ?company= through the same merged index. */
            return '<strong>' + esc(c.s.name) + '</strong>'
              + ' <a href="' + HUBP + 'company-report/?company=' + encodeURIComponent(c.s.name) + '" target="_blank" rel="noopener" style="font-size:12px;color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;">company report ↗</a>'
              + (pr ? ' — ' + pr : '')
              + (why ? '<br><span style="color:#6b7684;font-size:12.5px;">' + why + '</span>' : '');
          });
          var basisNote = cr.basis === 'evidence'
            ? 'Ranked by how directly each one competes with you: a shared framework for this speciality first, then products of the same kind as yours. '
              + (cr.total > comp.length ? 'Top ' + comp.length + ' of ' + cr.total + ' shown. ' : '')
            : 'The Hub holds no framework or typed product for your company to rank rivals on, so these are suppliers in this speciality, most products first. ';
          h += panel('Your competitors' + (sp ? ' in ' + esc(sp) : '') + ' — and how you stack up',
            li(rows)
            + '<div style="margin-top:8px;font-size:12px;color:#6f6b5e;">' + basisNote + '</div>'
            + '<div style="margin-top:8px;">Compare product-for-product on the ' + link('Compare tab', 'compare') + ', and open any rival’s full profile in the ' + link('supplier directory', 'suppliers') + '.'
            + ' Then make your case where you win: ' + (v ? esc(v.angle) : 'your strengths') + ' — backed by the value figure below, not a feature list.</div>', '#6B2A34');
        }
      }

      var vbp = 'Build the numbers in the <strong>Value Case Calculator</strong> (cost of the problem × frequency × efficacy × directness) and hand over a figure they can take to finance. ' + link('Open the Value Case Calculator', 'calc') + '.';
      h += panel('The value case', (aud && AUD[aud] && AUD[aud].key === 'green' ? 'Frame value as patient, planet and public purse. ' : (v && /price/.test(v.angle) ? 'Lead with the saving, then the value story. ' : 'Lead with value, not price — the national procurement standard. ')) + vbp);

      if (!isEarly && co && co.frameworks && co.frameworks.length){
        /* A curated seed line marked "not verified" sat above the record that
           verifies the same framework (Coloplast: "NHS Supply Chain — Urology &
           Bowel Management: not verified — check" above the launch-brief entry
           naming Coloplast Limited on it, 19/11/2026). Where a verified entry
           for the same framework is present, the unverified line is dropped;
           where it is the only entry it stays, flag and all. */
        var fwVerified = {};
        co.frameworks.forEach(function(f){ if (!/not verified/i.test(String(f.value || '') + ' ' + String(f.note || ''))) fwVerified[fwKey(f.name)] = 1; });
        var fwList = co.frameworks.filter(function(f){
          return !(/not verified/i.test(String(f.value || '') + ' ' + String(f.note || '')) && fwVerified[fwKey(f.name)]);
        });
        var fr = fwList.map(function(f){ return '<strong>' + esc(f.name) + '</strong>' + (f.value ? ' — ' + esc(f.value) : '') + (f.dates ? ' <span style="color:#6b7684;">(' + esc(f.dates) + ')</span>' : '') + (f.note ? '<br><span style="color:#6b7684;">' + esc(f.note) + '</span>' : ''); });
        h += panel('Frameworks & timing', li(fr) + '<div style="margin-top:8px;">A framework’s final year is the selling window — see the ' + link('Frameworks, Tenders and Awards page', 'frameworks') + '.</div>');
      }

      var nat = (cfg.nationalKeyInfo || []).map(function(n){ return '<strong>' + esc(n.title) + '</strong> — ' + esc(n.detail) + '<br><span style="color:#0B1C33;">Use it:</span> ' + esc(n.use); });
      if (nat.length){ h += panel('What’s changed nationally (use these)', li(nat)); }

      /* An alert carrying no title and no product name renders as an empty bullet,
         which reads as a broken panel rather than as "nothing to report". The old
         guard only counted alerts, so one text-less entry was enough to print a
         bare dot. Drop the unrenderable ones, and if none survive, drop the panel
         — no panel is the honest empty state here, not an empty one. */
      if (!isEarly && co && co.alerts && co.alerts.length){
        /* With a speciality chosen, an alert filed under a different one is
           still shown (a rep must know their own recalls) but under its own
           label, so a hip-stem notice never reads as wound care news. An alert
           with no speciality, or one that cannot be resolved, stays in the
           main list (07/12/2026). */
        var wantA = sp ? wantedIds(sp) : null;
        var mine = [], other = [];
        co.alerts.forEach(function(a){
          var txt = String(a.title || a.p || '').trim();
          if (!txt) return;
          var line = (a.date ? '<span style="color:#6b7684;">' + esc(a.date) + '</span> — ' : '') + esc(txt);
          var ids = wantA && a.speciality ? canonIds([a.speciality]) : [];
          if (ids.length && !ids.some(function(id){ return wantA.indexOf(id) !== -1; })) other.push(line + ' <span style="color:#6b7684;">(' + esc(a.speciality) + ')</span>');
          else mine.push(line);
        });
        if (mine.length || other.length){
          h += panel('Your live alerts & recalls',
            (mine.length ? li(mine.slice(0,4)) : '<div>None filed under this speciality.</div>')
            + (other.length ? '<div style="margin-top:8px;font-weight:700;">Elsewhere in your company:</div>' + li(other.slice(0,2)) : '')
            + '<div style="margin-top:8px;">Know your own position — and watch the ' + link('Live Desk', 'livedesk') + ' for competitors’.</div>');
        }
      }

      if (tr){
        /* A hand-written profile quotes the waiting list as it stood when it was
           researched (often July or August 2026), while the panel below carries
           the latest NHS England month. Say which is current rather than leave
           two different waiting lists side by side (20/11/2026). */
        var ctxRtt = /RTT|waiting list|within 18 weeks/i.test(tr.context || '');
        var curRtt = PRESS && PRESS.periods && PRESS.periods.rtt;
        var ctxMonth = (String(tr.context || '').match(/(January|February|March|April|May|June|July|August|September|October|November|December) 20\d\d/) || [])[0];
        var body = esc(tr.context)
          + (ctxRtt && curRtt && PRESS_BY_CODE[tr.code] && ctxMonth !== curRtt
              ? '<br><span style="color:#8a6d00;font-size:12.5px;">Waiting-list figures in this paragraph are as researched for the profile. The latest, NHS England RTT ' + esc(curRtt) + ', are under &#8220;Where the pressure is&#8221; below.</span>'
              : '')
          + (tr.news ? '<br><span style="color:#6b7684;">Recent: ' + esc(tr.news) + '</span>' : '');
        // From their own annual report — real figures, real source, no homework.
        if (tr.reportFacts && tr.reportFacts.length){
          var rf = tr.reportFacts.map(function(f){
            return esc(f.fact) + (f.figure ? ' — <strong>' + esc(f.figure) + '</strong>' : '')
              + (f.source ? ' <a href="' + esc(f.source) + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-size:11.5px;font-weight:600;">' + esc(f.where || 'source') + ' &#8599;</a>' : '');
          });
          body += '<div style="margin-top:10px;font-weight:700;">From their own annual report &amp; board papers:</div>' + li(rf);
        }
        // Their own board papers, each quote checked against the source.
        var bp = BOARD_BY_CODE[tr.code] || [];
        if (bp.length){
          body += '<div style="margin-top:10px;font-weight:700;">From their latest board papers:</div>' + li(bp.slice(0, 6).map(function(b){
            return esc(b.headline) + ' <a href="' + esc(b.paperUrl) + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-size:11.5px;font-weight:600;">'
              + esc(ukDate(b.meetingDate)) + ', ' + (/^\d+$/.test(b.page) ? 'page ' : '') + esc(b.page) + ' &#8599;</a>';
          }));
        }
        // Named people — verified from public sources.
        if (tr.people && tr.people.length){
          var pl = tr.people.map(function(p){
            var b = '<strong>' + esc(p.name) + '</strong> — ' + esc(p.role) + (p.note ? '. <span style="color:#6b7684;">' + esc(p.note) + '</span>' : '') + '<br>';
            if (p.linkedin) b += liBtn('LinkedIn profile', p.linkedin);
            else b += liBtn('Find them on LinkedIn', 'https://www.linkedin.com/search/results/people/?keywords=' + encodeURIComponent('"' + p.name + '" ' + trustShort(tr.name)));
            b += liBtn('Their recent posts', 'https://www.linkedin.com/search/results/content/?keywords=' + encodeURIComponent('"' + p.name + '"') + '&sortBy=%22date_posted%22');
            if (p.source) b += ' <a href="' + esc(p.source) + '" target="_blank" rel="noopener" style="font-size:11.5px;color:#6f6b5e;">verified source &#8599;</a>';
            return b;
          });
          body += '<div style="margin-top:10px;font-weight:700;">Publicly listed contacts to be aware of:</div>' + li(pl);
        }
        // Role-level fallbacks with one-click lookups.
        var ctc = (tr.contacts || []).map(function(c){
          return '<strong>' + esc(c.role) + '</strong> — ' + esc(c.note)
            + '<br>' + liBtn('Find them on LinkedIn', liPeopleUrl(c.role, tr.name))
            + liBtn('Their recent posts', liPostsUrl(c.role, tr.name));
        });
        if (ctc.length && !(tr.people && tr.people.length)){
          body += '<div style="margin-top:8px;font-weight:700;">Who you’re meeting — looked up for you (opens in your LinkedIn):</div>' + li(ctc);
        }
        // How their procurement actually works (booking systems, team structure).
        if (tr.structure){
          body += '<div style="margin-top:10px;font-weight:700;">How their procurement works:</div><div style="font-size:13px;line-height:1.6;color:#39424d;">' + esc(tr.structure) + '</div>';
        }
        // What voices at/around the trust are saying publicly.
        if (tr.voices && tr.voices.length){
          var vl = tr.voices.map(function(v){
            return '<strong>' + esc(v.who) + '</strong>' + (v.role ? ' (' + esc(v.role) + ')' : '') + (v.date ? ' <span style="color:#6f6b5e;font-size:11.5px;">' + esc(v.date) + '</span>' : '') + ' — ' + esc(v.what)
              + (v.source ? ' <a href="' + esc(v.source) + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-size:11.5px;font-weight:600;">source &#8599;</a>' : '');
          });
          body += '<div style="margin-top:10px;font-weight:700;">What they’re saying publicly:</div>' + li(vl);
        }
        /* FRESHNESS STAMP. A profile names real people in real posts, and a
           board changes without telling us. The refresh cycle re-checks a batch
           of twelve against the trust's own board pages and annual report and
           writes verifiedAt, but until 07/09/2026 nothing rendered it, so a rep
           had no way to tell a profile checked this week from one built in
           August and never looked at again. An unstamped profile says so
           plainly rather than staying silent, because silence reads as current. */
        body += '<div style="margin-top:12px;padding-top:8px;border-top:1px solid ' + LINE
          + ';font-size:11.5px;color:#6b7684;line-height:1.55;">' + verifiedLine(tr) + '</div>';
        h += panel('The trust: ' + esc(tr.name), body);
        h += pressurePanel(tr.code, sp);
        h += jagPanel(tr.code);
        h += contactsPanel(tr.code, tr.name, sp);
      } else if (trName && trName !== 'Other / any trust'){
        /* Every directory trust now gets a real profile built from verified
           data we already hold: the ODS register for who they are and who
           commissions them, the publishers' own figures for where they hurt,
           and Find a Tender for who to write to. What is NOT here is the
           hand-researched layer — annual-report quotes, procurement team
           structure, named executives — so the panel says so plainly rather
           than letting an incomplete profile read as the whole picture. */
        var de = DIRMAP[trName] || {};
        var meta = [];
        if (de.town) meta.push('HQ: ' + esc(de.town) + (de.postcode ? ' (' + esc(de.postcode) + ')' : ''));
        if (de.code) meta.push('ODS code: ' + esc(de.code));
        if (de.icbName) meta.push('Commissioned by ' + esc(de.icbName) + ' ICB');
        if (de.region) meta.push(esc(de.region));
        if (de.kind) meta.push(esc(de.kind));
        h += panel('The trust: ' + esc(trName),
          (meta.length ? '<span style="color:#6b7684;font-size:12.5px;">' + meta.join(' · ') + ' — NHS ODS register' + (de.bc ? ' · buying centre: ' + esc(de.bc) : '') + '</span>' : ''));
        h += pressurePanel(de.code, sp);
        h += jagPanel(de.code);
        h += contactsPanel(de.code, trName, sp);
        h += panel('What the Hub hasn’t researched here yet',
          'This trust has no hand-researched profile yet, so there is no annual-report detail, procurement team structure or named executive above — everything shown is straight from the published data. Fill the gap in three clicks:'
          + '<br>' + liBtn('Procurement lead on LinkedIn', liPeopleUrl('Head of Procurement', trName))
          + liBtn('Clinical leads on LinkedIn', liPeopleUrl('Clinical lead', trName))
          + ' <a href="https://www.google.com/search?q=' + encodeURIComponent('"' + trName + '" annual report') + '" target="_blank" rel="noopener" style="display:inline-block;background:#fff;border:1px solid ' + LINE + ';border-radius:99px;padding:3px 12px;font-size:11.5px;font-weight:700;color:#6B2A34;text-decoration:none;margin:3px 6px 0 0;">Find their annual report &#8599;</a>',
          '#8a8778');
      } else if (trName){
        h += panel('The trust', 'No seeded profile yet — pull the trust’s latest annual report and news for its strategy and cost pressures, identify the procurement lead and a clinical champion, and read their recent public LinkedIn posts before you go in.');
      }

      var howItems = [
        'Open in your company’s voice (' + (v ? esc(v.angle) : 'your strengths') + '), pitched at ' + (aud ? esc(aud) : 'the person in the room') + '.',
        'Lead the case with the Value Calculator figure, framed as value-based procurement.',
        (tr ? 'Tie it to the trust’s stated strategy and their real pressures.' : 'Ground it in the trust’s own report and news.'),
        'Know your competitors and where you win before you walk in.',
        'Use “how are you finding the new NHS Supply Chain catalogue?” as a natural opener.'
      ];
      h += panel('How to use this in the meeting', li(howItems));
      h += '<div style="background:#fdfbf6;border:1px solid #e0c98a;border-radius:10px;padding:16px 18px;margin:14px 0 6px;text-align:center;">'
        + '<div style="font-size:14.5px;line-height:1.65;color:#39424d;"><em>The Hub has done the homework — this is your intel. Your skill as a salesperson is what turns it into a sale: people buy from people, and the relationship matters. Walk in as a partner in their care, not a supplier at the door.</em></div>'
        + '<div style="font-size:13px;color:#0B1C33;font-weight:700;margin-top:8px;">&ldquo;Trust is the glue of life.&rdquo; &mdash; Stephen R. Covey</div>'
        + '</div>';
      h += '<div style="font-size:12px;color:#6f6b5e;margin-top:6px;">Assembled from the live Hub — supplier directory, frameworks, Live Desk and Tools. Verify framework/award status at source before quoting.</div>';
      return h;
    }
  }
})();
