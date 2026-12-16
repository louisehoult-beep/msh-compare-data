/* Medical Sales Intelligence Hub — Product Comparison tool (PRODUCT-FIRST, with live NHSSC detail).
   Enter YOUR product -> it auto-finds competitor products (same device type /
   speciality across other suppliers) -> compares at product level and shows the
   REAL NHS Supply Chain detail ON the page: product image, description, every pack
   variant with its NPC / MPC code and status (cached from the public NHSSC pilot
   catalogue). Then layers on the real difference, an optional audience angle (incl.
   the MSTP objection method) and an AI prompt. Copy-brief button included. */
(function () {
  var MOUNT = document.getElementById('msh-compare-tool');
  if (!MOUNT) return;
  var BASE = 'https://raw.githubusercontent.com/louisehoult-beep/msh-compare-data/main/';
  var GOLD = '#a8842c', OX = '#6B2A34', GRN = '#2E6B3E', INK = '#20303f', LINE = '#e6e2d8', PANEL = '#ffffff', SOFT = '#f7f5ef';
  /* The two sides, one colour each, used identically in the form and in every
     panel of the result. Slate rather than red for the competitor: on this tool
     the rival is a legitimate product, not a threat to be flagged. */
  var MINE_C = OX, MINE_BG = '#fbf3f4';
  var THEIR_C = '#2A5A6B', THEIR_BG = '#eff5f7';
  // Cache-buster changes once a day (matches the daily pipeline rebuild), not
  // on every page view — a per-millisecond buster defeats GitHub's/Fastly's
  // edge cache on every single request, which turns any GitHub-side hiccup
  // into a 100% member-facing failure instead of a partial one. 17/08/2026.
  var CB = '?cb=' + new Date().toISOString().slice(0, 10);
  var IDX = BASE + 'data/supplier-index.json' + CB;
  var CFG = BASE + 'data/prep-config.json' + CB;
  var SEED = BASE + 'data/supplier-seed.json' + CB;
  var NHSSC = BASE + 'data/nhssc-cache.json' + CB;
  /* The company's own website range — a different KIND of fact from everything
     else this tool loads, and kept separate for that reason. See the note where
     it is folded into PRODUCTS. */
  var RANGEURL = BASE + 'data/supplier-products.json' + CB;
  var RANGE = {};
  /* Per-PRODUCT detail read from each supplier's OWN product page (not the
     NHS Supply Chain catalogue, not the range-listing crawl above) — full
     description, features/benefits, image, and a flag when the supplier has
     changed the page since the last sweep. A different, additive fact from
     everything else this tool loads: see PDETAIL and pdetailFor() below for
     where it is kept clearly separate. */
  var PDETAILURL = BASE + 'data/supplier-product-detail.json' + CB;
  var PDETAIL = {};
  /* data/product-types.json — the single source of truth for the product-type
     taxonomy, shared with cloud-pipeline/sdt_match.py (Python, Supply Disruption
     Tracker matching). Until 07/09/2026 this tool carried its own literal copy,
     which was never updated when sdt_match.py was rewritten on 04/09/2026 (20
     categories added — theatre caps, PPE, continence, nutrition — see that
     file's history), so a member comparing e.g. two continence products here
     got no match where the Tracker would. Fetched at runtime like every other
     data file below; TYPES/GENERIC_TYPE_OVERRIDE/CANNULA_DISQUALIFIERS keep a
     baked-in fallback (the values below, correct as of 07/09/2026) so the tool
     still works — on the last-known-good taxonomy — if the fetch fails. */
  var PTYPESURL = BASE + 'data/product-types.json' + CB;
  /* NHS Supply Chain's Information for Clinical Choice grids — the ONLY
     like-for-like, multi-supplier specification data the Hub holds that is not
     a manufacturer describing its own product. Drives the Full differential
     panel; see differentialPanel() for why it is kept separate from everything
     else on this page. Fails soft: if the fetch dies the panel says so and the
     rest of the tool is untouched. */
  var ICCURL = BASE + 'data/icc-matrices.json' + CB;
  var ICC = {};
  /* One record per product, gathering EVERY source the Hub holds about it, with
     the source named against every value. Built by build_product_dossiers.py.
     One file per speciality built so far (wound, respiratory); a product
     outside all of them simply has no dossier and the block does not render.
     Every speciality's Dossier.key is "supplier|normalised name" (see the
     Python builder), so the fetched sets merge into one DOSSIERS map with no
     collision risk — a product belongs to one speciality in practice. */
  var DOSSIERURL = BASE + 'data/product-dossiers-wound.json' + CB;
  var DOSSIERURL_RESPIRATORY = BASE + 'data/product-dossiers-respiratory.json' + CB;
  /* Dermatology, added 30/09/2026. Unlike wound and respiratory this set is
     ANCHORED ON THE DRUG TARIFF: emollients have no NHS Supply Chain framework
     and no ICC matrix, so each BNF 21.22 (emollient devices) tariff line makes
     its own dossier, carrying its reimbursement price per pack and a stated
     `productType` of "emollient". That type is what lets two emollients be
     compared like for like: "Epimax original cream" carries no type word in
     its name, so name-typing alone left every emollient untyped and the
     Dermatology picker offered nothing to compare (Ego demo, 30/09/2026). */
  var DOSSIERURL_DERMATOLOGY = BASE + 'data/product-dossiers-dermatology.json' + CB;
  var DOSSIERS = {};
  /* Each product's Differentiator category ("wound:deb", Debridement &
     irrigation), keyed by NPC and by supplier + name. Built from
     data/differentiator.json by scripts/build_product_categories.py, which the
     Differentiator workflow runs in the same job. Drives the suggested rival
     (see competitorsOf); on a failed fetch the maps stay empty and the rival is
     found by the word match, as before 30/09/2026. */
  var PCATURL = BASE + 'data/product-categories.json' + CB;
  var PCAT_NPC = {}, PCAT_NAME = {};
  /* data/speciality-map.json: the one vocabulary that says "Continence",
     "Continence & urology" and "Continence / stoma" are the same speciality.
     Used to keep rivals inside the speciality of the product on the left (see
     specContext). On a failed fetch each label only matches itself. */
  var SPECMAPURL = BASE + 'data/speciality-map.json' + CB;
  var SPEC_IDS = {};

  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function el(tag, css, html){ var e = document.createElement(tag); if (css) e.style.cssText = css; if (html != null) e.innerHTML = html; return e; }
  function nk(s){ return String(s||'').toLowerCase().replace(/\s+/g,' ').trim(); }
  /* The dossier builder's own normaliser (build_product_dossiers.py nk()):
     '&' to 'and', every non-alphanumeric run to one space. Dossier keys are
     written with it, so a product name carrying '%', ':', brackets or '&'
     ("Zerobase 11% cream", "Hydromol Bath & Shower emollient") never matched
     its dossier through nk() above. Looked up as a second key, never instead. */
  function pk(s){ return String(s||'').toLowerCase().replace(/&/g,' and ').replace(/[^a-z0-9]+/g,' ').replace(/\s+/g,' ').trim(); }

  /* antimicrobial-line:start
     ANTIMICROBIAL ELEMENT, READ ONE CATALOGUE LINE AT A TIME (30/09/2026).
     Found on a HARTMANN prospect's own product: plain Atrauman (a non-medicated
     ointment wound contact layer, no silver) was shown carrying an
     "Antimicrobial element", because the seed product was the search term
     "Atrauman / Atrauman Silicone / Atrauman Ag" and the attribute was read off
     the text of EVERY line that term returned, Atrauman AG's included. Any
     grouping, now or later, does the same thing if the product-level attribute
     is "some line said silver", so the rule lives here, not in the grouping:
     a line carries the element only on its own NHS Supply Chain name and
     description, and a PRODUCT carries it only when every one of its lines
     does (see attrsOf). A partial range is reported as partial, never as yes.
     Silver counts only where the line is a dressing/catheter-type use of it:
     the cache also says SILVER for a hearing-aid colour, an instrument-tray
     lid, an archwire finish and an ECG electrode's silver/silver-chloride
     sensor, none of which is antimicrobial. The catalogue's own word
     ("antimicrobial", "anti-infective", "antibacterial") always counts. */
  function lineAntimicrobial(it, fallbackName){
    var t = (((it && it.name) || fallbackName || '') + ' | ' + ((it && it.desc) || '')).toLowerCase();
    if (/anti.?microbial|anti.?infective|antibacterial/.test(t)) return true;
    if (!/silver alloy|silver.?coated|\bsilver\b/.test(t)) return false;
    if (/silver\s*\/\s*silver chloride|silver chloride|silver sensor/.test(t)) return false;
    return /impregnat|alloy|coated|dressing|wound contact|alginate|gelling|catheter|sulfadiazine|ionic|nanocrystal/.test(t);
  }
  /* antimicrobial-line:end */

  /* catalogue-attrs:start
     EVERY CATALOGUE ATTRIBUTE, READ ONE LINE AT A TIME (30/09/2026).
     The antimicrobial fix above, applied to the rest of the aligned table.
     Each value comes from ONE catalogue line's own name and description; a
     product carries it only when every line does (see attrsOf), and a range
     where some lines do says so in words. The patterns below were checked
     against the whole NHSSC cache for readings in a non-attribute sense, and
     each exclusion is one that was live:
       powder   "powder free" on every glove was read as the format "powder"
       latex    "non-latex" gloves were read as natural rubber latex
       dehp     every "DEHP-free" / "dehp/phthalate-free" / "no DEHP" line was
                read as DEHP PRESENT
       thrombin "prothrombin time" test strips and Surgiflo's "(without
                thrombin)" were read as a biologic fibrin/thrombin material
       adhesive "adhesive border" foam dressings were read as the format
                "sealant/adhesive"
       applicator ChloraPrep's "sterile applicator" was read as a flowable
                haemostatic matrix
       sponge   scrub brushes' "integral sponge", "sponge forceps" and a
                swab "sponge counter bag" were read as a haemostatic sponge
       patch    an IO training model's "skin patch" was read as a patch
       knit     a gown's "knitted cuffs" was read as a knitted fabric */
  function lineAttrs(it, fallbackName){
    var t = (((it && it.name) || fallbackName || '') + ' | ' + ((it && it.desc) || '')).toLowerCase();
    var a = {};
    var haem = /haemosta|hemosta|sealant/.test(t);
    var noThr = t.replace(/without thrombin|prothrombin/g, ' ');
    if (/oxidised|oxidized|regenerated cellulose|\borc\b/.test(t)) a.material = 'oxidised regenerated cellulose (plant-derived)';
    else if (/gelatin/.test(t)) a.material = /porcine/.test(t) ? 'porcine gelatin' : 'gelatin';
    else if (/collagen/.test(t)) a.material = 'collagen (animal-derived)';
    else if (/\bfibrin\b|\bthrombin\b/.test(noThr)) a.material = 'biologic (fibrin/thrombin)';
    else if (/chitosan/.test(t)) a.material = 'chitosan';
    var noPf = t.replace(/powder.?free/g, ' ').replace(/knitted cuffs?/g, ' ');
    if (/fibrillar/.test(t)) a.form = 'fibrillar fabric';
    else if (/knit/.test(noPf)) a.form = 'knitted fabric';
    else if (/non.?woven/.test(t)) a.form = 'non-woven fabric';
    else if (/fabric/.test(t)) a.form = 'fabric';
    else if (/powder/.test(noPf)) a.form = 'powder';
    else if (/flowable|\bmatrix\b/.test(t) || (haem && /applicator/.test(t))) a.form = 'flowable matrix (applicator)';
    else if (haem && /patch/.test(t)) a.form = 'patch';
    else if ((haem || /gelatin/.test(t)) && /sponge/.test(t)) a.form = 'sponge';
    else if (/\bsealant\b|tissue adhesive|surgical adhesive|skin adhesive/.test(t)) a.form = 'sealant/adhesive';
    if (/medicinal product/.test(t)) a.reg = 'a licensed medicinal product';
    else if (/biocide/.test(t)) a.reg = 'a biocide (not a licensed medicine)';
    if (/latex.?free|non.?latex|free from latex|no latex/.test(t)) a.latex = 'latex-free';
    else if (/\blatex\b/.test(t)) a.latex = 'natural rubber latex';
    if (lineAntimicrobial(it, fallbackName)) a.silver = true;
    if (/blood control/.test(t)) a.bloodctl = true;
    if (/needle.?free/.test(t)) a.needlefree = true;
    if (/\btint/.test(t)) a.tint = true;
    var dehpFree = /dehp(?:\s*\/\s*phthalate)?.?free|non.?-?\s?dehp|no dehp|free (?:from|of) dehp|without dehp/;
    if (dehpFree.test(t)) a.dehpfree = true;
    else if (/\bdehp\b/.test(t)) a.dehp = true;
    return a;
  }
  /* Whole product from its lines: a value stands for the product only when
     EVERY line states that same value. Otherwise, where any line states
     something, `part[k]` holds a sentence saying exactly how much of the range
     it covers. Whole-product values drive every claim; `part` is display only. */
  var ATTR_KEYS = ['material','form','reg','latex','silver','bloodctl','needlefree','tint','dehp','dehpfree'];
  function productAttrs(items, fallbackName){
    var n = items.length, per = items.map(function(it){ return lineAttrs(it, fallbackName); });
    var a = { packs: n, part: {} };
    ATTR_KEYS.forEach(function(k){
      var counts = {}, order = [], stated = 0;
      per.forEach(function(l){
        if (l[k] === undefined) return;
        stated++;
        var v = String(l[k]);
        if (!counts[v]){ counts[v] = 0; order.push(v); }
        counts[v]++;
      });
      if (!stated) return;
      if (stated === n && order.length === 1){ a[k] = per[0][k]; return; }
      var tail = 'on ' + stated + ' of ' + n + ' catalogue pack lines only';
      if (order.length === 1){
        a.part[k] = order[0] === 'true' ? 'Stated ' + tail : order[0] + ' \u2014 ' + tail;
      } else {
        a.part[k] = 'varies by pack line: ' + order.map(function(v){ return (v === 'true' ? 'stated' : v) + ' (' + counts[v] + ')'; }).join(', ')
          + (stated < n ? ', not stated (' + (n - stated) + ')' : '');
      }
    });
    return a;
  }
  /* What a row shows: the whole-product value, else the partial-range sentence. */
  function shownAttr(A, k){ return A ? (A[k] !== undefined ? A[k] : (A.part && A.part[k]) || null) : null; }
  /* catalogue-attrs:end */

  // Baked-in fallback only — overwritten from data/product-types.json once that
  // fetch resolves (see the Promise.all below). Keep this in step with the JSON
  // file's own `types` array; verify.py's check_product_types() fails the
  // publish if this literal is ever restored as the tool's SOLE source again.
  var TYPES = ['antisepsis','antiseptic','chlorhexidine','skin prep','skin disinfect','disinfectant','applicator','swabstick','swab','tourniquet','blood culture','cannula','picc','midline','catheter','iol','intraocular','phaco','hearing aid','cochlear','stent','balloon','guidewire','sheath','mesh','suture','linear cutter','stapler','staple','skin closure','endoscopic suturing','endostitch','wound closure','tissue adhesive','glue','haemostat','sealant','dressing','foam','hydrocolloid','alginate','hydrofiber','silver','collagen','honey','barrier film','film dressing','bandage','compression','tape','plaster','npwt','negative pressure','wound','glove','gown','drape','wipe','sanitiser','irrigation','ventilator','anaesthesia','laryngoscope','airway','tracheostomy','tracheal','bronchoscope','endoscope','colonoscope','gastroscope','scope','infusion pump','syringe pump','pump','syringe','needle','lancet','connector','stopcock','extension set','giving set','iv set','flush','implant','knee','hip','shoulder','robot','freezer','refrigerator','incubator','analyser','sequencer','defibrillator','monitor','ultrasound','mri','ct scan','x-ray','mammography','bed mat ','bed pad','bed protector','bed','mattress','hoist','sling','wheelchair','cushion','dialyser','dialysis','apheresis','linac','brachytherapy','pacemaker','ablation','tavi','biopsy','warmer','warming','securement','ostomy','urostomy','stoma','nephrostomy','foley','feeding','enteral','feeding tube','peg tube','slide sheet','glucose','sensor','test strip','electrode','scalpel','blade','forceps','retractor','trocar','clip','clamp','specimen','drainage','chest drain','suction','mask','circuit','cpap','oxygen','nebuliser','filter','lubricant','bouffant','theatre cap','cap theatre','surgical cap','shoe cover','overshoe','coverall','apron','visor','face shield','respirator','scrub','incontinence pad','underpad','commode','bedpan','urinal','nutritional supplement','enteral feed','oral nutrition','all-in-one pad','shaped pad','rectangular pad','pull up pants','fixation pants','hand wash ','moisturiser','antimicrobial body wash','sick bag','disposable care'];
  // Also baked-in fallbacks for the same reason — see PTYPESURL note above.
  var GENERIC_TYPE_OVERRIDE = { catheter: 'cannula', wound: 'dressing', foam: 'dressing', stoma: 'ostomy', iol: 'intraocular', sealant: 'haemostat', pump: 'dispenser' };
  var CANNULA_DISQUALIFIERS = ['picc', 'central venous', 'central line'];
  /* One type for one kind of product: a matched keyword on the left is reported
     as the type on the right (data/product-types.json `type_alias`). */
  var TYPE_ALIAS = { 'endoscopic suturing': 'suture', 'endostitch': 'suture', 'linear cutter': 'stapler', 'bed mat': 'underpad', 'bed pad': 'underpad', 'bed protector': 'underpad' };
  /* A word in a name is not always the product (03/11/2026, Meril demo): "mesh"
     found bed-rail bumpers and wire baskets, "suture" found forceps and carts,
     and those filled the rival list ahead of real hernia mesh and sutures. */
  var TYPE_NOT = {
    mesh: /\b(bed|rail|siderail|bumper|basket|bag|sling|nebuli[sz]er|tray|cap|bin|shoe|hair|mitt|mitts|visor|laundry|cot|cradle|chair|filter|filters|hammock|bandage|bandages|hat|hats|nets|lead|shelf|mesh-free|fixation|universal|alto|pro-fit|pronto-fit|secure-fit|clip-fit)\b/i,
    suture: /\b(forceps|scissor|scissors|cart|couch|anchor|anchors|pack|packs|remov\w*|needle holders?|pusher|marker|button|clip|set|instruments?|fil de|smoother)\b/i
  };
  /* Words that contain a type word and are a different product altogether.
     Module scope: typeOf() runs while render() is still building PRODUCTS. */
  var TYPE_INSIDE = { ostomy: /gastrostomy|jejunostomy|tracheostomy/, haemostat: /forcep/ };
  var KEYPOINTS = {
    'BD — Becton, Dickinson': { 'nexiva': 'Closed IV system — fewer blood exposures/disconnections vs an open cannula', 'chloraprep': 'Licensed medicinal product (UK marketing authorisation) — 2% CHG / 70% IPA sterile applicator, indicated for skin disinfection before invasive procedures' },
    'GAMA Healthcare': { 'hexi-prep': 'Licensed medicine (PL 40867/0002) — sterile 2% CHG / 70% IPA pad; its indication covers invasive procedures NOT requiring a clean-air environment (vascular access focus, per GAMA\u2019s prescribing information)' },
    'PDI (EMEA)': { 'prevantics': '2% CHG / 70% IPA applicators (clear and tinted) — listed as a PT1 skin biocide in the UK; PDI\u2019s UK site states they are not intended for pre-surgical skin antisepsis' },
    'Coloplast': { 'speedicath': 'Ready-to-use hydrophilic catheter — no water needed' },
    'Smith+Nephew': { 'pico': 'Single-use NPWT, no canister — NICE MTG43 evidence' },
    'GBUK Group': { 'pahacel': 'Oxidised regenerated cellulose (ORC) haemostat — same class as Surgicel; knit and fibrillar formats on NHS Supply Chain', 'surgiclean': 'Absorbable haemostat range alongside Pahacel' },
    'Johnson & Johnson MedTech': { 'surgicel': 'The established ORC haemostat brand (Ethicon)', 'spongostan': 'Absorbable porcine gelatin sponge', 'surgiflo': 'Flowable gelatin haemostatic matrix' },
    'Baxter Healthcare Ltd': { 'floseal': 'Flowable gelatin + thrombin haemostatic matrix', 'tisseel': 'Two-component fibrin sealant', 'hemopatch': 'Sealing haemostat patch' }
  };
  var ANGLE = {
    'Price / cost': 'Compare framework price (NHS Supply Chain, confirmed) and whole-life cost, then link it to the trust’s own savings target (their latest annual report) and build the number in the Value Case Calculator.',
    'Value & capacity': 'Frame it as value-based procurement (save AND deliver value). Quantify the capacity/outcome gain in the Value Case Calculator, not as a features list.',
    'Clinical evidence': 'Put the published evidence side by side (NICE, trials) and cite it; where you have evidence they don’t, lead with it and offer a trial.',
    'Sustainability': 'Compare carbon and reusable-vs-single-use whole-life impact; bring your Carbon Reduction Plan (Evergreen scored at tender from Apr 2026); frame value as patient, planet and public purse.',
    'Objection handling (MSTP)': 'MSTP'
  };

  MOUNT.innerHTML = '<div style="font-family:Inter,system-ui,sans-serif;color:' + INK + ';padding:6px 0;">Loading comparison tool…</div>';
  /* supplier-product-detail.json is ~52 MB uncompressed and is read only when a
     comparison is drawn (ownPageBlock, specsOf). It used to hold the whole tool
     back on open; since 07/12/2026 the pickers open without it and runCompare()
     waits for it, so a comparison never renders "*info not found" for specs
     that simply had not arrived yet. */
  var PDETAIL_READY = false;
  var pdetailP = fetch(PDETAILURL).then(function(r){return r.json();}).catch(function(){return {products:{}};})
    .then(function(j){ PDETAIL = (j && j.products) || {}; PDETAIL_READY = true; });
  Promise.all([
    fetch(IDX).then(function(r){return r.json();}),
    fetch(CFG).then(function(r){return r.json();}),
    fetch(SEED).then(function(r){return r.json();}).catch(function(){return {suppliers:[]};}),
    fetch(NHSSC).then(function(r){return r.json();}).catch(function(){return {products:{}};}),
    fetch(RANGEURL).then(function(r){return r.json();}).catch(function(){return {suppliers:{}};}),
    Promise.resolve(null), /* PDETAIL: loaded above, off the critical path */
    // On any failure (network, 404, bad JSON) this resolves null and the baked-in
    // TYPES/GENERIC_TYPE_OVERRIDE/CANNULA_DISQUALIFIERS fallbacks above stand —
    // the tool degrades to the last-known-good taxonomy rather than dying.
    fetch(PTYPESURL).then(function(r){return r.json();}).catch(function(){return null;}),
    fetch(ICCURL).then(function(r){return r.json();}).catch(function(){return {matrices:{}};}),
    fetch(DOSSIERURL).then(function(r){return r.json();}).catch(function(){return {dossiers:[]};}),
    fetch(DOSSIERURL_RESPIRATORY).then(function(r){return r.json();}).catch(function(){return {dossiers:[]};}),
    fetch(PCATURL).then(function(r){return r.json();}).catch(function(){return {categories:{}};}),
    fetch(DOSSIERURL_DERMATOLOGY).then(function(r){return r.json();}).catch(function(){return {dossiers:[]};}),
    fetch(SPECMAPURL).then(function(r){return r.json();}).catch(function(){return {};})
  ]).then(function(res){
    var SM = res[12] || {};
    (SM.canonicalSpecialities || []).forEach(function(c){ SPEC_IDS[nk(c.label)] = [c.id]; });
    Object.keys(SM.supplierSpecialityMap || {}).forEach(function(l){ var to = SM.supplierSpecialityMap[l].to; if (to && to.length) SPEC_IDS[nk(l)] = to; });
    var PC = (res[10] && res[10].categories) || {};
    Object.keys(PC).forEach(function(c){
      (PC[c].npc || []).forEach(function(n){ (PCAT_NPC[n] = PCAT_NPC[n] || []).push(c); });
      var nm = PC[c].names || {};
      Object.keys(nm).forEach(function(sup){ nm[sup].forEach(function(n){ var k = sup + '|' + n; (PCAT_NAME[k] = PCAT_NAME[k] || []).push(c); }); });
    });
    RANGE = (res[4] && res[4].suppliers) || {};
    ICC = (res[7] && res[7].matrices) || {};
    ((res[8] && res[8].dossiers) || []).forEach(function(d){ DOSSIERS[d.key] = d; });
    ((res[9] && res[9].dossiers) || []).forEach(function(d){ DOSSIERS[d.key] = d; });
    // Never overwrites a wound/respiratory dossier: those carry richer sources.
    ((res[11] && res[11].dossiers) || []).forEach(function(d){ if (!DOSSIERS[d.key]) DOSSIERS[d.key] = d; });
    var PT = res[6];
    if (PT && Array.isArray(PT.types) && PT.types.length) TYPES = PT.types;
    if (PT && PT.generic_type_override) GENERIC_TYPE_OVERRIDE = PT.generic_type_override;
    if (PT && Array.isArray(PT.cannula_disqualifiers) && PT.cannula_disqualifiers.length) CANNULA_DISQUALIFIERS = PT.cannula_disqualifiers;
    if (PT && PT.type_alias) TYPE_ALIAS = PT.type_alias;
    render(res[0], res[1], res[2], res[3]);
  })
    .catch(function(){ MOUNT.innerHTML = '<div style="font-family:Inter,system-ui,sans-serif;color:#8a6d00;">Comparison tool temporarily unavailable — please try again shortly.</div>'; });

  function render(index, cfg, seed, nhssc){
    var suppliers = (index && index.suppliers) || [];
    var seedMap = {}; ((seed && seed.suppliers) || []).forEach(function(s){ seedMap[s.name] = s; });
    suppliers.forEach(function(s){ var sd = seedMap[s.name]; if (sd){ ['voice','products','frameworks','specialities'].forEach(function(k){ if (sd[k] && (!Array.isArray(sd[k]) || sd[k].length)) s[k] = sd[k]; });
      // alerts: union of curated seed + auto-detected index, deduped by url/title
      if (sd.alerts && sd.alerts.length){ var seenA = {}, mergedA = []; sd.alerts.concat(s.alerts || []).forEach(function(a){ var kk = String(a.url || a.title || '').toLowerCase(); if (kk && seenA[kk]) return; seenA[kk] = 1; mergedA.push(a); }); s.alerts = mergedA; } } });
    var have = {}; suppliers.forEach(function(s){ have[s.name] = 1; });
    ((seed && seed.suppliers) || []).forEach(function(s){ if (!have[s.name]){ s.curated = true; suppliers.push(s); } });

    /* SPECIALITY LABEL CANONICALISATION — Patient Handling only (26/08/2026).
       `s.specialities` is raw free text, written by whoever curated that one
       supplier record, and it has never been reconciled against a single
       vocabulary here (unlike comptab.js and supplier-search.js, which both
       resolve through compare-suppliers.json's canonical id first). Found live
       today: Patient Handling alone is split across three separate strings —
       "Moving and handling" (5 companies), "Patient handling" (53 companies —
       the 53-supplier framework roster, not a real per-product count), and
       "Patient handling and pressure area care" (1 company) — each a dead end
       on its own, with no way for a rep to know which of the three is "right".
       Folding all three into the one label the rest of the Hub already uses
       (compare-suppliers.json's `label`) fixes this speciality without
       touching how any of the other 45 are read. This is a targeted patch, not
       the general fix: the same fragmentation is very likely live for other
       specialities too (anything curated under more than one spelling) and
       needs the proper fix — resolving every supplier's raw text through
       data/speciality-map.json, the way comptab.js and supplier-search.js
       already do — as its own piece of work, not a side effect of this one. */
    var SPEC_CANON = { 'theatre / surgical': 'Theatres / surgical', 'moving and handling': 'Patient handling and pressure area care',
                        'patient handling': 'Patient handling and pressure area care' };
    suppliers.forEach(function(s){
      if (!s.specialities || !s.specialities.length) return;
      var seenC = {}, out = [];
      s.specialities.forEach(function(sp){
        var canon = SPEC_CANON[String(sp || '').toLowerCase()] || sp;
        if (!seenC[canon]){ seenC[canon] = 1; out.push(canon); }
      });
      s.specialities = out;
    });

    // Live NHSSC detail cache, keyed by normalised product name.
    var CACHE = {}; var cp = (nhssc && nhssc.products) || {};
    for (var k in cp){ CACHE[nk(k)] = cp[k]; }
    // Hoisted early (bug fix 03/09/2026): typeForProduct() is called below, in the
    // PRODUCTS-building loop, before program order reaches the GENERIC_TYPE_OVERRIDE /
    // CANNULA_DISQUALIFIERS var statements further down next to typeForProduct's own
    // definition. var hoisting only hoists the declaration, not the assignment, so
    // typeForProduct saw GENERIC_TYPE_OVERRIDE as undefined on every real page load and
    // threw reading its [t] lookup, which the outer Promise.all().catch() turned into
    // "Comparison tool temporarily unavailable" for every member, every time. Assigning
    // here, before first use, and leaving the later statements as harmless re-assigns
    // next to the documentation they belong with.
    // 30/09/2026: those two statements were `var` re-declarations, so inside
    // render() they SHADOWED the module-scope maps that data/product-types.json
    // overwrites at load: the JSON's generic_type_override and
    // cannula_disqualifiers never reached a member. The module-scope values
    // (JSON when fetched, the baked-in literals otherwise) are used as they are.
    // Products verified as NOT catalogue lines (capital equipment, software,
    // medicines-route etc.) — shown honestly instead of a dead-end lookup link.
    var NOTCAT = {}; var ncp = (nhssc && nhssc.notCatalogue) || {};
    for (var k2 in ncp){ NOTCAT[nk(k2)] = ncp[k2]; }
    function detailFor(prod){ return prod._detail || CACHE[nk(prod.name)] || null; }
    function liveItem(d){ if (!d || !d.items || !d.items.length) return null; for (var i=0;i<d.items.length;i++){ if (!d.items[i].status) return d.items[i]; } return d.items[0]; }
    // The supplier's OWN product-page detail — keyed exactly as
    // scripts/crawl_supplier_product_detail.py writes it: "supplier|normalised name".
    function pdetailFor(prod){ return PDETAIL[prod.supplier + '|' + nk(prod.name)] || null; }

    // Flatten to a product index.
    var PRODUCTS = [];
    var seenProd = {};
    /* ONE PRODUCT PER NHS SUPPLY CHAIN BRAND LINE (30/09/2026).
       Found live on a demo to HARTMANN: Wound care, product type Dressing, and
       their dressings were not in the list. A seed product is often a SEARCH
       TERM that groups several brands ("Cosmopor range; Peha-soft nitrile
       examination gloves", "Zetuvit Plus (super absorber); HydroClean Advance;
       ..."), and the catalogue cache holds every line that term returned. The
       tool treated the whole term as one product, so Cosmopor E, Cosmopor IV,
       Atrauman Silicone and Atrauman Ag could never be picked, and a term that
       mentioned gloves was typed "glove" and vanished from Dressing entirely.
       HARTMANN's own site refuses automated reading, so there is no company
       range to fall back on and the terms were all a rep ever saw.
       Where the cache for a term holds two or more differently named brand
       lines from THIS supplier, each brand line becomes its own product, named
       exactly as NHS Supply Chain names it, typed from its own catalogue
       description, and carrying only its own pack lines. Lines from any other
       supplier the search happened to return are never attributed to this one.
       Any part of the term the catalogue returned nothing for (Sorbalgon,
       Peha-soft) stays listed under its own words, so nothing is dropped. */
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
    suppliers.forEach(function(s){
      var fw = (s.frameworks && s.frameworks[0] && s.frameworks[0].name) || '';
      var fwD = (s.frameworks && s.frameworks[0] && s.frameworks[0].dates) || '';
      var ownFirst = ownFirstWords(s);
      function add(name, code, extra){
        if (seenProd[s.name + '|' + nk(name)]) return;
        seenProd[s.name + '|' + nk(name)] = 1;
        var prod = { name: name, code: code || '', supplier: s.name, specs: s.specialities || [], framework: fw, fwDates: fwD, voice: s.voice, type: '' };
        if (extra) for (var x in extra) prod[x] = extra[x];
        prod.type = statedType(s.name, name) || typeForProduct(name, prod._detail);
        PRODUCTS.push(prod);
        return prod;
      }
      (s.products || []).forEach(function(p){
        var name = typeof p === 'string' ? p : (p && p.name);
        if (!name) return;
        var entry = CACHE[nk(name)];
        var parts = splitSeedProduct(name, entry, s, ownFirst);
        if (!parts){ add(name, p && p.code); return; }
        parts.forEach(function(g){
          if (!g.line){ add(g.name, '', { term: name }); return; }
          var gw = firstWord(g.name);
          var made = add(g.name, '', { _detail: { supplier: entry.supplier, query: entry.query, items: g.items }, catalogueLine: true, term: name });
          /* Type. A brand line keeps the type the whole term had, as before,
             whenever its own name or catalogue text bears that type out. Where
             it does not (the Cosmopor lines of a term typed "glove" because it
             also names Peha-soft gloves), the line takes the curated term's own
             words for that brand, else the noun NHS Supply Chain opens every
             one of its descriptions with ("Dressing adhesive island ..."),
             else the term's type as before. A description that merely mentions
             a type word somewhere is not enough: measured on the whole cache
             that loose test re-typed 199 lines, many wrongly; the opening-noun
             test re-types 40, each checked by eye on 30/09/2026. */
          if (made){
            var termT = typeForProduct(name);
            var own = (g.name + ' ' + g.items.map(function(it){ return it.desc || ''; }).join(' ')).toLowerCase();
            if (termT && own.indexOf(termT) !== -1){
              made.type = termT;
            } else {
              var segT = '';
              String(name).split(';').forEach(function(seg){ if (!segT && firstWord(seg) === gw) segT = typeOf(seg); });
              var leads = {}, nLeads = 0, lead1 = '';
              g.items.forEach(function(it){ var l = leadType(it.desc); if (!leads[l]){ leads[l] = 1; nLeads++; lead1 = l; } });
              made.type = segT || ((nLeads === 1 && lead1) ? lead1 : '') || termT;
            }
          }
        });
        /* Marked after the lines, not before: a catalogue line can carry the
           same name as the term that found it ("MoliCare Premium Form 6D"). */
        seenProd[s.name + '|' + nk(name)] = 1;
      });
    });

    /* THE COMPANY'S OWN RANGE, ON TOP OF THE PROCUREMENT RECORD.
       The lists above are what the procurement record names — framework awards
       and catalogue lines — and for a big supplier that is a fraction of what
       they sell: the index knows 45 GBUK products against the 343 on GBUK's own
       site. A rep whose product was not in that 45 could not pick it, which made
       the tool look broken for the exact person it is for.

       These are marked `fromRange` and stay marked all the way to the result,
       because they are a WEAKER fact than a catalogue line. They came off the
       company's own website, so they prove the company sells it and prove
       nothing whatever about NHS Supply Chain. The Differential already prints
       "not stated in the catalogue entry" for anything the catalogue does not
       cover, so a range product degrades honestly instead of inventing detail.

       Never overrides: a product already known from the procurement record keeps
       that provenance. */
    var rangeAdded = 0;
    (function(){
      var byKey = {};
      for (var k in RANGE){
        var r = RANGE[k];
        var keys = [k].concat(r.aliases || []);
        for (var i = 0; i < keys.length; i++){ byKey[nk(keys[i])] = r; }
      }
      suppliers.forEach(function(s){
        var r = byKey[nk(s.name)];
        if (!r){
          var al = s.aliases || [];
          for (var i = 0; i < al.length && !r; i++){ r = byKey[nk(al[i])]; }
        }
        if (!r) return;
        (r.products || []).forEach(function(p){
          var name = p && p.n;
          if (!name || seenProd[s.name + '|' + nk(name)]) return;
          seenProd[s.name + '|' + nk(name)] = 1;
          rangeAdded++;
          PRODUCTS.push({ name: name, code: '', supplier: s.name, specs: s.specialities || [],
            framework: '', fwDates: '', voice: s.voice, type: typeForProduct(name),
            fromRange: true, division: p.division || '', rangeCategory: p.category || '' });
        });
      });
    })();
    /* A SUPPLIER'S SPECIALITIES ARE NOT EVERY PRODUCT'S (04/11/2026, Meril). Every
       product inherits all its supplier's specialities, so a supplier spanning
       five of them listed coronary stents and hip stems under Wound care. Where a
       captured range gives the company's own divisions, those decide it: a name
       rule first (first match wins), then the division. A division mapped to []
       shows only when no speciality is picked. These products are placed by hand,
       so the type list in SPECMAP does not narrow them again (specsStated). */
    var T_S = 'Theatres / surgical', MIS = 'Minimally invasive surgery', WC = 'Wound care', ORTHO = 'Orthopaedics and trauma', CARD = 'Cardiology';
    var PRODUCT_SPECS = {
      'Meril UK Pvt Ltd': {
        names: [
          [/intrauterine|\bmerite cu\b|^erinna$|^fiona$/i, []],
          [/cuvis/i, [ORTHO, T_S]],
          [/suture anchor/i, [ORTHO]],
          [/casting|pop bandage|pbt bandage|stockinette|cast padding/i, [ORTHO, T_S]],
          [/iv dressing|tracheal/i, [T_S]],
          [/suture|ligature|skin adhesive|skin staple/i, [T_S, MIS, WC]],
          [/bandage|dressing|\btape\b|gauze|lap sponge/i, [T_S, WC]]
        ],
        divisions: {
          'Endo Surgery': [T_S, MIS], 'Surgical Robots': [T_S, MIS], '360 Infection Prevention Solution': [T_S],
          'Orthopedics': [ORTHO], 'Sports Medicine': [ORTHO],
          'Vascular Intervention': [CARD], 'Peripheral Vascular Intervention': [CARD], 'Cardiac Surgery': [CARD],
          'Neurovascular': [], 'Ent': [], 'Diagnostics': [], 'Urology': []
        }
      }
    };
    Object.keys(PRODUCT_SPECS).forEach(function(sup){
      var rule = PRODUCT_SPECS[sup], divOf = {};
      ((RANGE[sup] || {}).products || []).forEach(function(p){ if (p && p.n) divOf[nk(p.n)] = p.division || ''; });
      PRODUCTS.forEach(function(p){
        if (p.supplier !== sup) return;
        var hit = rule.names.filter(function(r){ return r[0].test(p.name); })[0];
        var specs = hit ? hit[1] : rule.divisions[p.division || divOf[nk(p.name)]];
        if (specs){ p.specs = specs; p.specsStated = true; }
      });
    });
    /* The longest product-type word a catalogue description OPENS with. */
    function leadType(desc){
      var d = String(desc || '').toLowerCase().replace(/^\s+/, ''), best = '';
      for (var i = 0; i < TYPES.length; i++){ var t = TYPES[i].trim(); if (t && d.indexOf(t) === 0 && t.length > best.length) best = t; }
      return aliasType(best);
    }
    function typeOf(n){ n = (n||'').toLowerCase(); for (var i=0;i<TYPES.length;i++){ if (n.indexOf(TYPES[i]) !== -1){ var not = TYPE_INSIDE[TYPES[i]]; if (not && not.test(n)) continue; return aliasType(TYPES[i].trim()); } } return ''; }
    function aliasType(t){ return (t && TYPE_ALIAS && typeof TYPE_ALIAS[t] === 'string') ? TYPE_ALIAS[t] : t; }
    // Type from the product name; if the name has no category word, fall back to the
    // real NHS Supply Chain catalogue description (e.g. "Intermittent Catheter…",
    // "IV Cannula…") so cached products still match like-for-like.
    /* Generic-name overrides — a name-typed word on the left is replaced by
       the word on the right ONLY when the live NHSSC catalogue description
       contains that right-hand word literally. Each pair below was checked
       individually against the full cache (824 products), because the
       obvious blanket fix — trust the description over the name for every
       product — was tried first and mis-typed ~170 unrelated products (a
       static foam mattress became "pump", a GI sealant became "cannula")
       from stray words elsewhere in longer description text. Every pair here
       is a genuine same-speciality mix-up (both words sit in the same
       SPECMAP list, so a rep narrowing "3 · Product type" to one word loses
       products correctly filed under the other) and was hand-checked against
       real examples before being added:
         catheter  -> cannula     BD/Terumo name plain cannulas "...Catheter"
                                   (Nexiva, Cathena, Surflo) but NHSSC files
                                   them as "Safety Integrated Cannula...".
         wound     -> dressing    Family-level names like "ActivHeal (wound)"
                                   vs. NHSSC's specific "Foam dressing...".
         foam      -> dressing    Same pattern, foam-specific families.
         stoma     -> ostomy      "...Ileostomy Pouch..." contains "ostomy".
         iol       -> intraocular NHSSC always spells out "Intraocular lens".
         sealant   -> haemostat   NHSSC's own "Haemostat Sealant/Product".
       Checked and REJECTED as a straight pair-and-scan: picc -> cannula.
       "Nutriline" and "Premicath" (both PICC lines) matched "cannula" from a
       stray mention elsewhere in NHSSC's fuller text. The catheter -> cannula
       override below caught the SAME trap on a product not literally named
       "picc": "neonatal/paediatric catheters" is a central-venous PICC line
       whose own description says so explicitly ("PICC Line for Premature
       Babies...", "Catheter central venous peripherally inserted...") and
       ALSO happens to mention "cannula" describing a component (the
       introducer sheath). So the override below additionally excludes any
       product whose description mentions "picc" or "central venous" —
       cheap insurance against exactly this failure mode recurring under a
       generic name. Re-checked against the full cache with that exclusion in
       place: all 6 pairs below still fire on the same verified examples,
       and "neonatal/paediatric catheters" no longer misfires. Fixed
       02/09/2026. GENERIC_TYPE_OVERRIDE and CANNULA_DISQUALIFIERS moved to
       module scope 07/09/2026 so data/product-types.json can override them
       once fetched — see PTYPESURL above. */
    /* A product type STATED by its dossier (today: the Drug Tariff's BNF
       21.22 emollient section) outranks one guessed from words in the name —
       "GlucoRx Allpresan diabetic foam cream" is an emollient, not a foam
       dressing. Only a dossier that carries productType answers; everything
       else falls through to name-typing exactly as before. */
    function statedType(supplier, name){
      var d = DOSSIERS[supplier + '|' + nk(name)] || DOSSIERS[supplier + '|' + pk(name)];
      return (d && d.productType) || '';
    }
    function typeForProduct(name, dGiven){
      var t = typeOf(name);
      if (t && TYPE_NOT[t] && TYPE_NOT[t].test(name)) return '';
      var override = GENERIC_TYPE_OVERRIDE[t];
      if (override){
        var d = dGiven || CACHE[nk(name)];
        if (d && d.items){
          var allDesc = '';
          for (var i = 0; i < d.items.length; i++){ allDesc += ' ' + (d.items[i].desc || '').toLowerCase(); }
          var disqualified = false;
          if (override === 'cannula'){
            for (var q = 0; q < CANNULA_DISQUALIFIERS.length; q++){ if (allDesc.indexOf(CANNULA_DISQUALIFIERS[q]) !== -1){ disqualified = true; break; } }
          }
          if (!disqualified && allDesc.indexOf(override) !== -1) return override;
        }
      }
      if (!t){ var d2 = dGiven || CACHE[nk(name)]; if (d2 && d2.items){ for (var j = 0; j < d2.items.length && !t; j++){ t = typeOf(d2.items[j].desc || ''); } } }
      return t;
    }
    function kp(prod){ var m = KEYPOINTS[prod.supplier]; if (!m) return ''; var n = prod.name.toLowerCase(); for (var k in m){ if (n.indexOf(k) !== -1) return m[k]; } return ''; }

    // Outside margin so the tool doesn't run to the edge of the page (Lou, 06/08/2026).
    var wrap = el('div', 'font-family:Inter,system-ui,sans-serif;color:' + INK + ';padding:0 clamp(10px,3vw,34px);box-sizing:border-box;');
    wrap.appendChild(el('div', 'text-transform:uppercase;letter-spacing:2px;font-size:11px;font-weight:700;color:' + OX + ';', 'Medical Sales Intelligence Hub'));
    wrap.appendChild(el('div', 'font-size:24px;font-weight:800;margin:2px 0 4px;', 'The Differential'));
    wrap.appendChild(el('div', 'font-size:14px;line-height:1.6;color:#4a5766;max-width:760px;margin-bottom:12px;', 'Pick your <strong>speciality</strong>, then your company and product on the left. On the right, tell us who you’re up against — a specific rival if you know one, or leave it blank and we’ll suggest your closest tracked match. You get the two <strong>side by side</strong>: real NHS Supply Chain images and codes, their catalogue facts lined up, what actually differs, and the questions to ask in the room.'));

    // Search flow: 1 Speciality -> 2 Company (only firms indexed in that
    // speciality) -> 3 Product type -> 4 product name OR NHSSC code (YOUR product), then a
    // second, explicit "Compare against" product -> Compare.
    var SUPOBJ = {}; suppliers.forEach(function(s){ SUPOBJ[s.name] = s; });
    var SPECMAP = {
      'vascular access': ['cannula','picc','midline','catheter','connector','flush','securement','needle','syringe','extension set','giving set','iv set','stopcock','infusion pump','syringe pump','pump','antisepsis','antiseptic','skin prep','skin disinfect','applicator','swabstick','swab','tourniquet','blood culture'],
      'wound care': ['dressing','foam','hydrocolloid','alginate','hydrofiber','silver','collagen','honey','barrier film','film dressing','bandage','compression','npwt','negative pressure','wound','tape','plaster','sealant','swab','skin closure','wound closure'],
      'surgical haemostasis': ['haemostat','sealant','suture','stapler','staple','skin closure','wound closure','tissue adhesive','glue'],
      'enteral feeding': ['enteral','feeding','feeding tube','peg tube','syringe','connector'],
      'patient handling': ['slide sheet','sling','hoist','bed','mattress','cushion','wheelchair','underpad'],
      'continence': ['catheter','ostomy','urostomy','stoma','foley','nephrostomy','drainage','incontinence pad','all-in-one pad','shaped pad','rectangular pad','pull up pants','fixation pants','underpad'],
      'ophthalmology': ['iol','intraocular','phaco'],
      'dermatology / skin': ['emollient'],
      'diabetes': ['glucose','sensor','test strip','lancet','needle','pump'],
      'surgery / theatres': ['suture','stapler','staple','haemostat','sealant','drape','gown','glove','scalpel','blade','forceps','retractor','trocar','clip','clamp','mesh','skin closure','tissue adhesive','electrode','suction','warming','warmer','scope','endoscope']
    };
    // The canonicalisation above (SPEC_CANON) folds Patient Handling's three raw
    // labels into "Patient handling and pressure area care" — SPECMAP's key has
    // to match that exact string lower-cased, so the type-narrowing above still
    // fires for it, same list as the short 'patient handling' key.
    SPECMAP['patient handling and pressure area care'] = SPECMAP['patient handling'];
    /* WOUND CARE NOW TAKES SWABS AND SKIN CLOSURE STRIPS (30/09/2026). HARTMANN's
       ES Gauze (typed "swab") and Omnistrip (typed "skin closure") vanished the
       moment a rep picked Wound care, because neither type was on the list.
       Adding "swab" alone would also have pulled in every skin-prep wipe a wound
       supplier sells, so a swab is kept out of Wound care when its own name or
       catalogue text says it is a skin-prep or theatre swab. Checked on the
       whole index the day it was added: the lines this keeps out are Aero's
       alcohol and povidone-iodine wipes, Crest's pre-injection swabs and
       Mölnlycke's abdominal and surgical (theatre) swabs; gauze and non-woven
       wound swabs, Cutimed Sorbact Swab, and the skin closure and wound closure
       strips of Crest, Aero and HARTMANN stay in. */
    var SPEC_NOT = {
      'wound care': { 'swab': /alcohol|isopropyl|\bipa\b|iodine|chlorhexidine|pre.?injection|abdominal|surgical swab|x.?ray/ }
    };
    function specExcludes(specKey, p){
      var ex = SPEC_NOT[specKey] && SPEC_NOT[specKey][p.type];
      if (!ex) return false;
      var d = detailFor(p);
      var txt = (p.name + ' ' + ((d && d.items) || []).map(function(it){ return it.desc || ''; }).join(' ')).toLowerCase();
      return ex.test(txt);
    }
    /* RIVALS STAY IN THE SPECIALITY (Lou, 26/11/2026: "if I filter by company
       and then product, all products in the comparisons are still coming up but
       only products in the same speciality should come up"). The right-hand side
       used to narrow by product type only, and by nothing at all until a single
       product was named, so a company + product type left the whole index there.
       A product's own Differentiator category outranks its supplier's list of
       specialities, because every product inherits the whole of that list. */
    var SPEC_EXTRA = { 'surgery / theatres': ['theatres'], 'patient handling and pressure area care': ['handling'] };
    /* Differentiator category areas that sit inside a wider speciality. */
    var AREA_IDS = { closure: ['closure','theatres'], mis: ['mis','theatres'], surgical: ['surgical','theatres'], gastro: ['gastro','endoscopy'], endourology: ['endourology','continence'], ultrasound: ['ultrasound','imaging'] };
    function idsOfSpec(label){ var k = nk(label); return SPEC_IDS[k] || SPEC_EXTRA[k] || [k]; }
    function addTo(set, ids){ ids.forEach(function(i){ set[i] = 1; }); return set; }
    function hits(set, S){ for (var k in set){ if (S[k]) return true; } return false; }
    function anyKey(set){ for (var k in set) return true; return false; }
    function areaIds(cat){ var a = cat.split(':')[0]; var ids = AREA_IDS[a] || [a]; return (cat === 'closure:strips' || cat === 'closure:adhes') ? ids.concat('wound') : ids; }
    function ownIds(p){ if (!p._sids){ p._sids = {}; (p.specs || []).forEach(function(sp){ addTo(p._sids, idsOfSpec(sp)); }); } return p._sids; }
    var TYPE_IDS = {};
    function typeIds(t){
      if (!t) return {};
      if (!TYPE_IDS[t]){ TYPE_IDS[t] = {}; for (var k in SPECMAP){ if (SPECMAP[k].indexOf(t) !== -1) addTo(TYPE_IDS[t], idsOfSpec(k)); } }
      return TYPE_IDS[t];
    }
    /* A catheter or cannula that says what it is for. Read before its category
       and its supplier's list, which for a broad firm would let its angiography and
       central venous lines through as continence rivals. */
    var CATH_SPEC = [
      [/intermittent|foley|urinary|urethral|ureter|nephrostomy|bladder|leg bag/, ['continence','endourology']],
      [/central venous|\bpicc\b|midline|peripheral i\.?v|\bi\.?v\.? (catheter|cannula)|arterial line/, ['vascular','anaesthesia']],
      [/angiograph|angioplasty|coronary|\bptca\b|\bpci\b|\bivus\b|guiding|electrode|ablation|thrombolysis|microcatheter|balloon dilat|imaging catheter|transseptal|atrial/, ['cardiology','vascsurg','imaging']],
      [/dialysis/, ['renal','vascular']],
      [/suction/, ['respiratory','anaesthesia','theatres']],
      [/umbilical|neonatal/, ['neonatal','vascular']]
    ];
    function namedIds(p){
      var n = p.name.toLowerCase().replace(/_/g, ' ');
      if (!/catheter|cannula|picc|midline/.test(n)) return null;
      for (var i = 0; i < CATH_SPEC.length; i++){ if (CATH_SPEC[i][0].test(n)) return addTo({}, CATH_SPEC[i][1]); }
      return null;
    }
    /* The speciality a product itself belongs to: where its categories and its
       type agree, that; otherwise its main category plus whichever of its
       supplier's specialities fit its type; otherwise the supplier's list. */
    function productSpecIds(p){
      if (p._pids) return p._pids;
      var own = ownIds(p), T = typeIds(p.type), both = {}, out = {};
      if (p.specsStated) return (p._pids = own);
      var named = namedIds(p);
      if (named) return (p._pids = named);
      Object.keys(catsOf(p)).forEach(function(c){ areaIds(c).forEach(function(i){ if (T[i]) both[i] = 1; }); });
      if (anyKey(both)) return (p._pids = both);
      var main = catOf(p);
      if (main) addTo(out, areaIds(main));
      for (var i in T){ if (own[i]) out[i] = 1; }
      return (p._pids = anyKey(out) ? out : own);
    }
    /* The speciality rivals must share. The picked speciality wins; otherwise it
       is read off the product, or off everything the left-hand filters leave. */
    function specContext(mine){
      var spec = selSpec.sel.value;
      if (spec && (!mine || inSpec(mine, spec))) return addTo({}, idsOfSpec(spec));
      var S = {};
      if (mine) addTo(S, Object.keys(productSpecIds(mine)));
      else if (selSup.sel.value || selType.sel.value){
        /* Across several products, the categorised ones speak for the range;
           supplier-wide labels are only used where none is categorised. */
        var left = subset(), cated = left.filter(function(p){ return catOf(p); });
        (cated.length ? cated : left).forEach(function(p){ for (var i in productSpecIds(p)) S[i] = 1; });
      }
      return anyKey(S) ? S : null;
    }
    /* typed: the rivals are already held to one product type. Without that, a
       supplier-wide speciality is not enough to show an uncategorised product
       belongs (a sunscreen from a wound care supplier is not a wound product). */
    function sharesSpec(p, S, typed){
      if (!S) return true;
      var spec = selSpec.sel.value;
      if (spec && specExcludes(spec.toLowerCase(), p)) return false;
      if (p.specsStated) return hits(ownIds(p), S);
      var main = catOf(p);
      /* The device-type list narrows this side exactly as it does the left. */
      var allowed = (spec && !typed) ? SPECMAP[spec.toLowerCase()] : null;
      if (allowed && p.type && allowed.indexOf(p.type) === -1) return false;
      var named = namedIds(p);
      if (named) return hits(named, S);
      if (!main){
        if (typed) return hits(ownIds(p), S);
        var own = ownIds(p);
        return Object.keys(typeIds(p.type)).some(function(i){ return own[i] && S[i]; });
      }
      if (areaIds(main).some(function(i){ return S[i]; })) return true;
      /* A type that only ever belongs to one speciality (haemostat) outweighs
         a stray category on a supplier who works in that speciality. */
      var T = Object.keys(typeIds(p.type));
      return T.length === 1 && !!S[T[0]] && !!ownIds(p)[T[0]];
    }
    /* THE TWO SIDES, SIDE BY SIDE — in the form as well as the result.
       Lou, 06/08/2026: the form stacked "your product" above "compare against",
       so the two things being compared never sat alongside each other until
       after you pressed Compare. They are now two columns, colour-coded, and
       THE SAME TWO COLOURS CARRY THROUGH TO EVERY PANEL OF THE RESULT —
       oxblood is always yours, slate is always theirs. Deliberately not
       red-vs-green: the competitor is not the villain, and a rep who is shown
       one is a rep who badmouths one. */
    var twoCol = el('div', 'display:flex;flex-wrap:wrap;gap:12px;margin-bottom:10px;align-items:stretch;');

    var colMine = el('div', 'flex:1 1 300px;min-width:0;background:' + MINE_BG + ';border:1px solid ' + MINE_C + ';border-top:3px solid ' + MINE_C + ';border-radius:10px;padding:12px;');
    colMine.appendChild(el('div', 'font-size:11px;font-weight:800;text-transform:uppercase;letter-spacing:1.5px;color:' + MINE_C + ';margin:0 0 9px;', 'Your product'));
    var bar = el('div', 'display:flex;flex-direction:column;gap:10px;');
    var supNames0 = [], supSeen0 = {};
    PRODUCTS.forEach(function(p){ if (!supSeen0[p.supplier]){ supSeen0[p.supplier] = 1; supNames0.push(p.supplier); } });
    function byLower(a, b){ return a.toLowerCase() < b.toLowerCase() ? -1 : 1; }
    supNames0.sort(byLower);
    /* SPECIALITY FIRST, THEN COMPANY (Lou, 11/08/2026). Step 1 used to be a
       list of every tracked supplier, and the speciality was whatever that one
       firm happened to sell into. A rep comes at this from the clinical area,
       so the area is asked for first and the company list is cut to the firms
       actually indexed in it. Both sides are built from PRODUCTS, so the picker
       can never offer a speciality/company pair with nothing behind it. */
    var SPEC_COS = {}, ALLSPECS = [];
    PRODUCTS.forEach(function(p){
      (p.specs || []).forEach(function(sp){
        if (!sp) return;
        if (!SPEC_COS[sp]){ SPEC_COS[sp] = {}; ALLSPECS.push(sp); }
        SPEC_COS[sp][p.supplier] = 1;
      });
    });
    ALLSPECS.sort(byLower);
    function companiesIn(spec){
      if (!spec || !SPEC_COS[spec]) return supNames0.slice();
      return Object.keys(SPEC_COS[spec]).sort(byLower);
    }
    var selSpec = mkSelect('1 · Speciality', [''].concat(ALLSPECS));
    var selSup = mkSelect('2 · Company', [''].concat(supNames0));
    var selType = mkSelect('3 · Product type', ['']); selType.sel.disabled = true;
    var pbox = el('div', 'display:flex;flex-direction:column;gap:4px;min-width:0;');
    pbox.appendChild(el('label', 'font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:#6b7684;', '4 · Product name or NHSSC code'));
    var inp = el('input', 'padding:10px 12px;border:1px solid ' + LINE + ';border-radius:8px;font-size:14px;background:#fff !important;color:#20303f !important;'); inp.type='text'; inp.setAttribute('list','msh-prod-list'); inp.placeholder='e.g. Pahacel — or a code like ELS924';
    var dl = el('datalist'); dl.id='msh-prod-list';
    pbox.appendChild(inp); pbox.appendChild(dl);
    bar.appendChild(selSpec.box); bar.appendChild(selSup.box); bar.appendChild(selType.box); bar.appendChild(pbox);
    colMine.appendChild(bar);

    /* Explicit "compare against" product — the fix for the tool silently
       auto-picking a rival with no way to name one. Left blank, it still falls
       back to the closest tracked match (see updateSuggestPlaceholder /
       runCompare below) so the tool never dead-ends a rep who doesn't know
       exactly who they're up against. */
    var colTheirs = el('div', 'flex:1 1 300px;min-width:0;background:' + THEIR_BG + ';border:1px solid ' + THEIR_C + ';border-top:3px solid ' + THEIR_C + ';border-radius:10px;padding:12px;');
    colTheirs.appendChild(el('div', 'font-size:11px;font-weight:800;text-transform:uppercase;letter-spacing:1.5px;color:' + THEIR_C + ';margin:0 0 9px;', 'Their product'));
    var bar2 = el('div', 'display:flex;flex-direction:column;gap:10px;');
    var selSup2 = mkSelect('Their company (optional)', [''].concat(supNames0));
    var pbox2 = el('div', 'display:flex;flex-direction:column;gap:4px;min-width:0;');
    pbox2.appendChild(el('label', 'font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:#6b7684;', 'Their product name or NHSSC code'));
    var inp2 = el('input', 'padding:10px 12px;border:1px solid ' + LINE + ';border-radius:8px;font-size:14px;background:#fff !important;color:#20303f !important;'); inp2.type='text'; inp2.setAttribute('list','msh-prod-list2'); inp2.placeholder='type a specific rival product or code (optional — we’ll suggest one)';
    var dl2 = el('datalist'); dl2.id='msh-prod-list2';
    pbox2.appendChild(inp2); pbox2.appendChild(dl2);
    bar2.appendChild(selSup2.box); bar2.appendChild(pbox2);
    bar2.appendChild(el('div', 'font-size:11.5px;color:#5f6b74;line-height:1.5;margin-top:2px;', 'Leave blank and we’ll pick your closest tracked match.'));
    colTheirs.appendChild(bar2);

    twoCol.appendChild(colMine); twoCol.appendChild(colTheirs);
    wrap.appendChild(twoCol);

    /* COVERAGE, STATED HONESTLY. Lou asked for a line saying the tool "only
       compares products on framework". It does not, and saying so would
       misdescribe it: PRODUCTS is built from each tracked supplier's own indexed
       range, and the framework shown against a product is merely that supplier's
       FIRST framework — many entries are on no framework at all, and some tracked
       suppliers hold none. So this says what is actually true, and offers the same
       way out: ask, and it gets added. */
    var askSub = encodeURIComponent('Product request — Medical Sales Intelligence Hub');
    var askBody = encodeURIComponent('Please add this to the comparison tool:\n\nProduct:\nCompany:\nSpeciality / what it is:\nA link if you have one:\n');
    var cov = el('div', 'font-size:12.5px;line-height:1.6;color:#6b7684;background:' + SOFT + ';border:1px solid ' + LINE + ';border-radius:9px;padding:9px 13px;margin:0 0 12px;');
    cov.innerHTML = 'These dropdowns cover the <strong>' + PRODUCTS.length.toLocaleString('en-GB') + ' products indexed across ' + Object.keys(SUPOBJ).length + ' tracked suppliers</strong> — not the whole market. '
      + (rangeAdded ? '<strong>' + (PRODUCTS.length - rangeAdded).toLocaleString('en-GB') + '</strong> come from the procurement record — framework awards and NHS Supply Chain catalogue lines. The other <strong>' + rangeAdded.toLocaleString('en-GB') + '</strong> come from four suppliers’ own product websites, are marked <em>company’s own range</em> wherever they appear, and prove only that the company sells the item: they say nothing about NHS Supply Chain. ' : '')
      + 'A product that is missing is <strong>not yet indexed</strong>, not "nothing found". '
      + '<a href="mailto:louisehoult@elevateandthrive.uk?subject=' + askSub + '&body=' + askBody + '" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;">Ask for something to be added &rarr;</a> '
      + '<span style="color:#6f6b5e;">— usually live within a working day.</span>';
    wrap.appendChild(cov);
    /* Two speciality filters, and they do different jobs. SPECMAP narrows by
       DEVICE TYPE and covers nine specialities; inSpec narrows to the products
       of suppliers indexed in the speciality and covers all of them. With
       speciality now the first question, the second matters most — without it,
       picking a speciality outside SPECMAP's nine narrowed nothing at all and
       the type list still ran to every type on the Hub. */
    function inSpec(p, spec){ return !spec || (p.specs || []).indexOf(spec) !== -1; }
    function rawTypesFor(sup, spec){
      var allowed = spec ? SPECMAP[spec.toLowerCase()] : null;
      var seenT = {}, out = [];
      PRODUCTS.forEach(function(p){
        if (sup && p.supplier !== sup) return;
        if (!inSpec(p, spec)) return;
        if (!p.type) return;
        if (allowed && !p.specsStated && allowed.indexOf(p.type) === -1) return;
        if (spec && specExcludes(spec.toLowerCase(), p)) return;
        if (!seenT[p.type]){ seenT[p.type] = 1; out.push(p.type); }
      });
      out.sort(); return out;
    }
    function subset(){
      var sup = selSup.sel.value, spec = selSpec.sel.value, typ = selType.sel.value;
      var allowed = (spec && !typ) ? SPECMAP[spec.toLowerCase()] : null;
      return PRODUCTS.filter(function(p){
        if (sup && p.supplier !== sup) return false;
        if (!inSpec(p, spec)) return false;
        if (typ && p.type !== typ) return false;
        if (allowed && !p.specsStated && p.type && allowed.indexOf(p.type) === -1) return false;
        if (spec && specExcludes(spec.toLowerCase(), p)) return false;
        return true;
      });
    }
    function refreshList(){
      dl.innerHTML = '';
      var seenO = {};
      subset().slice(0, 500).forEach(function(p){ var v = p.name + '  ·  ' + p.supplier; if (!seenO[v]){ seenO[v] = 1; var o = el('option'); o.value = v; dl.appendChild(o); } });
    }
    function fillSel(sel, opts, labelFn){
      sel.innerHTML = '';
      var o0 = el('option'); o0.value = ''; o0.textContent = '— all —'; sel.appendChild(o0);
      opts.forEach(function(o){ var op = el('option'); op.value = o; op.textContent = labelFn ? labelFn(o) : o; sel.appendChild(op); });
    }
    // "Compare against" datalist + placeholder — mirrors refreshList() above but
    // for the explicit second product, scoped to the same device type as "your
    // product" once resolved (and defaulting to "not your own supplier").
    function resolveByCodeOrName(v, pool){
      if (!v) return null;
      var code = v.toUpperCase().replace(/[^A-Z0-9]/g, '');
      if (code.length >= 4 && /\d/.test(code)){
        /* A brand line split out of a grouped term carries its own pack lines. */
        var byLine = PRODUCTS.filter(function(p){ return p._detail && (p._detail.items || []).some(function(it){ return it.npc === code || it.mpc === code; }); })[0];
        if (byLine) return byLine;
        for (var ck in cp){
          if ((cp[ck].items || []).some(function(it){ return it.npc === code || it.mpc === code; })){
            var m = PRODUCTS.filter(function(p){ return nk(p.name) === nk(ck); })[0];
            if (m) return m;
          }
        }
      }
      function find(list){
        return list.filter(function(p){ return (p.name+'  ·  '+p.supplier) === v; })[0]
            || list.filter(function(p){ return p.name.toLowerCase() === v.toLowerCase(); })[0]
            || list.filter(function(p){ return v && p.name.toLowerCase().indexOf(v.toLowerCase()) !== -1; })[0];
      }
      return find(pool) || find(PRODUCTS);
    }
    function resolveMine(){
      var v = inp.value.trim();
      var pool = subset();
      var m = resolveByCodeOrName(v, pool);
      if (!m && !v && pool.length && pool.length <= 1) m = pool[0];
      return m;
    }
    function updateSuggestPlaceholder(){
      var mine = resolveMine();
      if (mine){
        var comps = competitorsOf(mine, selSup2.sel.value);
        inp2.placeholder = comps.length ? ('e.g. ' + comps[0].name + '  ·  ' + comps[0].supplier) : 'type a specific rival product or code';
      } else {
        inp2.placeholder = 'type a specific rival product or code (optional — we’ll suggest one)';
      }
    }
    /* THEIRS = ACTUAL COMPETITORS ONLY. Lou, 06/08/2026: picking a rival company
       used to list that company's WHOLE range, because a chosen supplier returned
       early and skipped the device-type test. Comparing a haemostat and selecting
       Johnson & Johnson offered CARTO 3, VARIPULSE, Impella and Monarch — ablation
       catheters and a surgical robot. The type test now applies whether or not a
       supplier has been picked, so the list only ever holds things that could
       genuinely compete with the product on the left. */
    function rivalsOf(mine, supFilter){
      /* With no single product named yet, the company and product type already
         picked on the left still narrow this side. */
      var own = mine ? mine.supplier : selSup.sel.value;
      var type = mine ? mine.type : selType.sel.value;
      var S = specContext(mine);
      return PRODUCTS.filter(function(p){
        if (own && p.supplier === own) return false;                 // never your own range
        if (supFilter && p.supplier !== supFilter) return false;
        if (type && p.type !== type) return false;                   // untyped can't be shown to compete
        return sharesSpec(p, S, !!type);
      });
    }
    function refreshList2(){
      dl2.innerHTML = '';
      var mine = resolveMine();
      var seenO = {};
      /* Rebuild the company list first: it drops a choice that no longer competes. */
      refreshRivalCompanies(mine);
      var list = rivalsOf(mine, selSup2.sel.value);
      /* Nothing picked anywhere: the whole index is no help as a dropdown. */
      if (!mine && !selSpec.sel.value && !selSup.sel.value && !selType.sel.value) list = list.slice(0, 500);
      list.forEach(function(p){
        var v = p.name + '  ·  ' + p.supplier;
        if (!seenO[v]){ seenO[v] = 1; var o = el('option'); o.value = v; dl2.appendChild(o); }
      });
    }
    /* And the company list on the right is rebuilt from those rivals, so it holds
       only suppliers that actually offer something comparable — not all 345. */
    function refreshRivalCompanies(mine){
      var keep = selSup2.sel.value;
      var names = {}, out = [];
      rivalsOf(mine, '').forEach(function(p){ if (!names[p.supplier]){ names[p.supplier] = 1; out.push(p.supplier); } });
      out.sort(function(a, b){ return a.toLowerCase() < b.toLowerCase() ? -1 : 1; });
      var lbl = selSup2.box.querySelector('label');
      var type = mine ? mine.type : selType.sel.value;
      if (lbl) lbl.textContent = type
        ? ('Their company — ' + out.length + ' with a ' + type)
        : 'Their company (optional)';
      selSup2.sel.innerHTML = '';
      var o0 = el('option'); o0.value = ''; o0.textContent = '— any competitor —'; selSup2.sel.appendChild(o0);
      out.forEach(function(n){ var o = el('option'); o.value = n; o.textContent = n; selSup2.sel.appendChild(o); });
      // Keep the rep's choice if it still competes; otherwise fall back to "any".
      selSup2.sel.value = (keep && out.indexOf(keep) !== -1) ? keep : '';
    }
    function capType(t){ return t.charAt(0).toUpperCase() + t.slice(1); }
    /* Step 1 -> 2. The company list is re-cut to the speciality every time, and
       a company already chosen is kept only if it survives the cut — leaving a
       firm selected that sells nothing in the new speciality is how the product
       list silently empties with no reason on screen. */
    selSpec.sel.addEventListener('change', function(){
      var spec = selSpec.sel.value, keep = selSup.sel.value;
      var cos = companiesIn(spec);
      fillSel(selSup.sel, cos);
      selSup.sel.value = (keep && cos.indexOf(keep) !== -1) ? keep : '';
      var lbl = selSup.box.querySelector('label');
      if (lbl) lbl.textContent = spec ? ('2 · Company — ' + cos.length + ' in this speciality') : '2 · Company';
      fillSel(selType.sel, rawTypesFor(selSup.sel.value, spec), capType);
      selType.sel.disabled = false;
      refreshList();
      refreshList2();
      updateSuggestPlaceholder();
    });
    selSup.sel.addEventListener('change', function(){
      fillSel(selType.sel, rawTypesFor(selSup.sel.value, selSpec.sel.value), capType);
      selType.sel.disabled = false;
      inp.value = '';
      refreshList();
      refreshList2();
      updateSuggestPlaceholder();
    });
    selType.sel.addEventListener('change', function(){
      /* A product of another type left in the box would keep steering the rivals. */
      var typ = selType.sel.value, held = inp.value.trim() && resolveMine();
      if (typ && held && held.type !== typ) inp.value = '';
      refreshList(); refreshList2(); updateSuggestPlaceholder();
    });
    inp.addEventListener('input', function(){ refreshList2(); updateSuggestPlaceholder(); });
    selSup2.sel.addEventListener('change', function(){ refreshList2(); updateSuggestPlaceholder(); });
    refreshList();
    refreshList2();
    updateSuggestPlaceholder();

    // Your edge: the reason the trust would switch — the case builder leads with this.
    var opt = el('div', 'display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;margin:-6px 0 14px;padding-left:2px;');
    var ebox = el('div', 'display:flex;flex-direction:column;gap:4px;min-width:min(300px,100%);flex:2;'); /* min() keeps it inside a 390px phone (12/11/2026) */
    ebox.appendChild(el('label', 'font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:#6b7684;', 'Your edge — what are you giving them? (recommended)'));
    var edgeInp = el('input', 'padding:9px 12px;border:1px solid ' + LINE + ';border-radius:8px;font-size:13.5px;background:#fff !important;color:#20303f !important;');
    edgeInp.type = 'text'; edgeInp.placeholder = 'e.g. 15% saving vs incumbent · next-day supply · on-site training · UK stockholding';
    ebox.appendChild(edgeInp); opt.appendChild(ebox);
    var selAng = mkSelect('Objection / angle (optional)', ['', 'Price / cost', 'Value & capacity', 'Clinical evidence', 'Sustainability', 'Objection handling (MSTP)']);
    opt.appendChild(selAng.box); wrap.appendChild(opt);

    // Optional prices: reps often don't have them — when they do, the savings
    // calculation becomes the number for procurement.
    var priceRow = el('div', 'display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;margin:-6px 0 14px;padding:10px 12px;background:' + SOFT + ';border:1px dashed ' + LINE + ';border-radius:10px;');
    priceRow.appendChild(el('div', 'flex-basis:100%;font-size:12.5px;font-weight:700;color:#5a6470;', 'Do you know the current prices? If so, add them and the savings are calculated below. (optional — leave blank if not)'));
    function mkNum(label, ph, width){
      var box = el('div', 'display:flex;flex-direction:column;gap:4px;min-width:' + width + 'px;');
      box.appendChild(el('label', 'font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:#5f6b78;', esc(label)));
      var inpN = el('input', 'padding:9px 12px;border:1px solid ' + LINE + ';border-radius:8px;font-size:13.5px;background:#fff !important;color:#20303f !important;');
      inpN.type = 'text'; inpN.inputMode = 'decimal'; inpN.placeholder = ph;
      box.appendChild(inpN); return { box: box, inp: inpN };
    }
    var pMine = mkNum('Your price per unit (\u00a3)', 'e.g. 0.85', 170);
    var pTheirs = mkNum('Their price per unit (\u00a3)', 'incumbent / competitor', 170);
    var pVol = mkNum('Units the hospital buys per year', 'e.g. 20000', 220);
    priceRow.appendChild(pMine.box); priceRow.appendChild(pTheirs.box); priceRow.appendChild(pVol.box);
    wrap.appendChild(priceRow);
    var btnRow = el('div', 'margin:-4px 0 14px;');
    var btn = el('button', 'background:#6B2A34 !important;color:#ffffff !important;border:0;border-radius:8px;padding:12px 28px;font-weight:800;font-size:15px;cursor:pointer;letter-spacing:.3px;box-shadow:0 1px 3px rgba(0,0,0,.15);', 'Compare');
    btnRow.appendChild(btn);
    wrap.appendChild(btnRow);
    function numOf(inpEl){ var v = parseFloat(String(inpEl.inp.value).replace(/[\u00a3,\s]/g, '')); return (isFinite(v) && v > 0) ? v : null; }
    function mkSelect(label, opts){
      var box = el('div', 'display:flex;flex-direction:column;gap:4px;min-width:210px;');
      box.appendChild(el('label', 'font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:#5f6b78;', esc(label)));
      var sel = el('select', 'padding:9px 10px;border:1px solid ' + LINE + ';border-radius:8px;font-size:13.5px;background:#ffffff !important;color:#20303f !important;');
      opts.forEach(function(o){ var op = el('option'); op.value = o; op.textContent = o || '— none —'; sel.appendChild(op); });
      box.appendChild(sel); return { box: box, sel: sel };
    }


    /* ================================================================
       FULL DIFFERENTIAL — up to 10 products side by side, on NHS-authored
       specifications rather than manufacturer marketing copy.

       WHERE THE DATA COMES FROM, AND WHY IT IS A DIFFERENT KIND OF FACT
       ----------------------------------------------------------------
       Everything else this tool shows about a product is either the NHS
       Supply Chain catalogue description or the supplier's own words about
       its own product. This panel is neither. NHS Supply Chain's Clinical
       Collaboration Teams publish "Information for Clinical Choice" grids:
       one clinical category, every supplier on the catalogue in it, and the
       same specification measured the same way down every column - fluid
       handling in g/10cm2, wear time in days, latex-free yes or no. They are
       authored with NHS clinical stakeholders, for clinicians choosing
       between products. That is the only genuinely like-for-like comparison
       data the Hub has, which is why this panel exists and why it is kept
       visually distinct from the pairwise tool above it.

       THE CATEGORY LOCK IS NOT A UI CONVENIENCE, IT IS THE RULE
       --------------------------------------------------------
       A specification only means anything against the same specification.
       "Absorbency 4.43" is comparable with another foam dressing's absorbency
       and meaningless against a suction catheter's. So products are chosen
       WITHIN one ICC category, never across two, exactly as the Differentiator
       feed's own rule requires. Mixing sub-categories inside a category is
       allowed but called out, because "Bordered" and "Non-Bordered Lite" are
       not quite the same test either.

       EMPTY CELLS ARE NOT ZEROS
       -------------------------
       A blank in an ICC grid means that document did not state it for that
       product. It is not a "no", not a zero, and not a worse score. It renders
       as an explicit gap, and a row where nothing is stated for any chosen
       product is dropped rather than padding the table with silence.
       ================================================================ */
    var ICC_MAX = 10;

    /* Identity columns are the product's name badge, not specifications, so
       they are rendered in the column header rather than repeated as rows. */
    var ICC_IDENTITY = ['Supplier', 'Brand', 'NPC', 'MPC'];
    var ICC_INTERNAL = ['_sub_category', '_source_page', '_source_document'];

    function iccCategories(){
      var out = [];
      for (var name in ICC){
        if (!Object.prototype.hasOwnProperty.call(ICC, name)) continue;
        var m = ICC[name];
        if (m && m.products && m.products.length > 1) out.push(m);
      }
      /* A category holding one product cannot be a comparison, so it is never
         offered - the same rule verify.py applies to the Differentiator. */
      out.sort(function(a, b){ return a.category.toLowerCase() < b.category.toLowerCase() ? -1 : 1; });
      return out;
    }

    function iccLabel(p){
      var brand = p.Brand || p.Description || p.NPC;
      var sup = p.Supplier ? ' · ' + p.Supplier : '';
      return brand + sup + (p.NPC ? '  (' + p.NPC + ')' : '');
    }

    function iccStated(v){ return v != null && String(v).trim() !== ''; }

    /* The document's own dash. ICC grids print "-" where the team looked and
       found the attribute did not apply; that is the document saying something,
       and it is not the same fact as a cell it never filled in. Both are shown,
       differently, rather than flattened into one. */
    function iccCell(v){
      if (!iccStated(v)) return '<span style="font-size:11px;color:#6f6b5e;">not stated</span>';
      if (String(v).trim() === '-') return '<span style="font-size:12px;color:#6b7684;" title="The document prints a dash here">&ndash;</span>';
      return esc(v);
    }

    /* Live NHSSC pack/price detail for an ICC-sourced product, joined by its
       own NPC code — added 08/09/2026 (^o366) once seed_nhssc_from_icc_npc.js
       started widening the cache. Namespaced "NPC:<code>" so it can never
       collide with the name-keyed entries refresh_nhssc_cache.py writes; a
       code the cache does not (yet) hold returns nothing rather than a dead
       link, exactly like the rest of this file's honest-empty-state rule. */
    function iccLiveLink(npc){
      if (!npc) return '';
      var d = cp['NPC:' + npc];
      if (!d || !d.items || !d.items.length) return '';
      return '<a href="' + lookupUrl(npc) + '" target="_blank" rel="noopener" '
        + 'style="color:inherit;text-decoration:underline;">live NHSSC listing &#8599;</a>';
    }

    function iccSourceNote(m){
      var issued = m.issued ? ddmm(m.issued) : 'undated';
      var note = 'NHS Supply Chain, Information for Clinical Choice &mdash; <strong>'
        + esc(m.category) + '</strong>, issued ' + esc(issued) + '. '
        + 'Authored by their Clinical Collaboration Teams with NHS clinical stakeholders.';
      if (m.listing_status === 'unlinked'){
        /* Said plainly rather than hidden: NHS Supply Chain has taken this
           document off its index page but is still serving the file itself.
           A rep quoting a 2022 absorbency figure needs to know that. */
        note += '<br><strong>NHS Supply Chain no longer lists this document</strong> on its '
          + 'Information for Clinical Choice index, though it still publishes the file itself. '
          + 'Treat the figures as correct <em>as issued</em>, and confirm against the '
          + 'manufacturer&rsquo;s current IFU before quoting anything clinically.';
      }
      return note + ' <a href="' + esc(m.source_url) + '" target="_blank" rel="noopener" '
        + 'style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;">Open the source document &#8599;</a>';
    }

    function iccTable(m, chosen){
      if (chosen.length < 2){
        return '<div style="padding:14px;border:1px dashed ' + LINE + ';border-radius:10px;'
          + 'font-size:13px;color:#6b7684;">Choose at least two products to compare.</div>';
      }

      var cols = (m.columns || []).filter(function(c){
        return ICC_IDENTITY.indexOf(c) === -1 && ICC_INTERNAL.indexOf(c) === -1;
      });

      var rows = '', shown = 0;
      for (var i = 0; i < cols.length; i++){
        var key = cols[i];
        var vals = chosen.map(function(p){ return p[key]; });
        /* Don't pad the page: a row no chosen product says anything about
           teaches nothing. Same rule the catalogue table above already uses. */
        if (!vals.some(iccStated)) continue;
        shown++;

        /* Highlight only where the products genuinely differ on a stated
           value. A row where two are silent is not a difference. */
        var stated = vals.filter(iccStated).map(function(v){ return String(v).trim(); });
        var differs = stated.length > 1 && stated.some(function(v){ return v !== stated[0]; });

        rows += '<tr style="border-top:1px solid ' + LINE + ';vertical-align:top;'
          + (differs ? 'background:#fbf6ec;' : '') + '">'
          + '<th scope="row" style="padding:7px 10px;font-size:12px;color:#6b7684;text-align:left;'
          + 'font-weight:600;position:sticky;left:0;background:' + (differs ? '#fbf6ec' : '#fff') + ';">'
          + esc(key) + '</th>';
        for (var c = 0; c < vals.length; c++){
          rows += '<td style="padding:7px 10px;font-size:12.5px;color:#39424d;min-width:150px;">'
            + iccCell(vals[c]) + '</td>';
        }
        rows += '</tr>';
      }

      if (!shown){
        return '<div style="padding:14px;border:1px dashed ' + LINE + ';border-radius:10px;'
          + 'font-size:13px;color:#6b7684;">This document states no specification for the '
          + 'products chosen. Nothing is shown rather than an empty grid.</div>';
      }

      var head = '<th style="padding:8px 10px;font-size:10.5px;text-transform:uppercase;'
        + 'letter-spacing:.5px;color:#6f6b5e;text-align:left;position:sticky;left:0;background:'
        + SOFT + ';">Specification</th>';
      for (var j = 0; j < chosen.length; j++){
        var p = chosen[j];
        head += '<th style="padding:8px 10px;font-size:11.5px;color:#fff;background:'
          + (j === 0 ? MINE_C : THEIR_C) + ';text-align:left;min-width:150px;">'
          + esc(p.Brand || p.Description || p.NPC)
          + '<div style="font-weight:400;font-size:10px;opacity:.9;margin-top:2px;">'
          + esc(p.Supplier || '') + (p.NPC ? ' &middot; ' + esc(p.NPC) : '')
          + (p.NPC && iccLiveLink(p.NPC) ? ' &middot; ' + iccLiveLink(p.NPC) : '') + '</div></th>';
      }

      var subs = {}; chosen.forEach(function(p){ if (p._sub_category) subs[p._sub_category] = 1; });
      var mixed = Object.keys(subs).length > 1;
      var warn = mixed
        ? '<div style="margin-top:10px;padding:9px 11px;background:' + SOFT + ';border:1px dashed '
          + GOLD + ';border-radius:8px;font-size:12px;color:#7a5b14;line-height:1.5;">'
          + '<strong>These products sit in different sub-categories of this document</strong> ('
          + Object.keys(subs).map(esc).join(' &middot; ') + '). NHS Supply Chain groups them separately '
          + 'because they are not measured on quite the same basis. Read across with that in mind.</div>'
        : '';

      return warn
        + '<div style="overflow-x:auto;margin-top:10px;-webkit-overflow-scrolling:touch;">'
        + '<table style="border-collapse:collapse;background:#fff;border:1px solid ' + LINE + ';'
        + 'border-radius:10px;min-width:100%;">'
        + '<thead><tr style="text-align:left;background:' + SOFT + ';">' + head + '</tr></thead>'
        + '<tbody>' + rows + '</tbody></table></div>'
        + '<div style="font-size:11.5px;color:#6f6b5e;margin-top:6px;line-height:1.5;">'
        + 'Shaded rows are where the chosen products actually differ on a stated value. '
        + '<em>not stated</em> means this document does not give that specification for that '
        + 'product &mdash; <strong>not</strong> that the product lacks it. A dash is the '
        + 'document&rsquo;s own dash.</div>';
    }

    function differentialPanel(){
      var cats = iccCategories();
      var panel = el('div', 'margin-top:26px;padding-top:20px;border-top:2px solid ' + LINE + ';');
      panel.id = 'msh-differential';

      panel.appendChild(el('div',
        'font-size:11px;font-weight:800;text-transform:uppercase;letter-spacing:1.5px;color:#0B1C33;margin:0 0 6px;', 'Full differential'));
      panel.appendChild(el('div',
        'font-size:13.5px;color:#39424d;line-height:1.6;margin:0 0 12px;max-width:70ch;',
        'Put up to ' + ICC_MAX + ' products side by side on <strong>NHS-authored specifications</strong> '
        + '&mdash; not manufacturer marketing. Pick a clinical category, then add the products you '
        + 'want to see against each other. ' + cats.length + ' categories available.'));

      if (!cats.length){
        panel.appendChild(el('div', 'font-size:13px;color:#6b7684;',
          'The Information for Clinical Choice feed was unreachable, so nothing is shown here.'));
        return panel;
      }

      var controls = el('div', 'display:flex;gap:12px;flex-wrap:wrap;align-items:flex-end;margin-bottom:12px;');
      var catSel = mkSelect('Clinical category', cats.map(function(m){
        return m.category + '  (' + m.products.length + ' products)';
      }));
      controls.appendChild(catSel.box);
      panel.appendChild(controls);

      var picker = el('div', 'display:flex;flex-direction:column;gap:8px;margin-bottom:10px;');
      panel.appendChild(picker);

      var addBtn = el('button',
        'padding:8px 14px;border:1px solid ' + GOLD + ';background:#fff;color:#7a5b14;'
        + 'border-radius:8px;font-size:13px;font-weight:700;cursor:pointer;', '+ Add another product');
      var addWrap = el('div', 'display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:12px;');
      addWrap.appendChild(addBtn);
      var countNote = el('span', 'font-size:12px;color:#6f6b5e;');
      addWrap.appendChild(countNote);
      panel.appendChild(addWrap);

      var tableBox = el('div');
      panel.appendChild(tableBox);
      var srcBox = el('div', 'margin-top:10px;padding:10px 12px;background:' + SOFT + ';border:1px dashed '
        + GOLD + ';border-radius:8px;font-size:12px;color:#5a4a20;line-height:1.55;');
      panel.appendChild(srcBox);

      var slots = [];

      function currentMatrix(){ return cats[catSel.sel.selectedIndex] || cats[0]; }

      function chosenProducts(){
        var m = currentMatrix(), out = [];
        slots.forEach(function(sel){
          var i = parseInt(sel.value, 10);
          if (i >= 0 && m.products[i]) out.push(m.products[i]);
        });
        return out;
      }

      function draw(){
        var m = currentMatrix();
        tableBox.innerHTML = iccTable(m, chosenProducts());
        srcBox.innerHTML = iccSourceNote(m);
        countNote.textContent = slots.length + ' of ' + ICC_MAX + ' products';
        addBtn.style.display = slots.length >= ICC_MAX ? 'none' : '';
      }

      function addSlot(preselect){
        if (slots.length >= ICC_MAX) return;
        var m = currentMatrix();
        var rowEl = el('div', 'display:flex;gap:8px;align-items:center;');
        var sel = el('select',
          'flex:1 1 320px;min-width:0;padding:9px 10px;border:1px solid ' + LINE
          + ';border-radius:8px;font-size:13.5px;background:#ffffff !important;color:#20303f !important;');

        var none = el('option'); none.value = '-1'; none.textContent = '— choose a product —';
        sel.appendChild(none);
        m.products.forEach(function(p, i){
          var op = el('option'); op.value = String(i); op.textContent = iccLabel(p); sel.appendChild(op);
        });
        if (preselect != null && m.products[preselect]) sel.value = String(preselect);

        var del = el('button',
          'padding:8px 11px;border:1px solid ' + LINE + ';background:#fff;color:#6b7684;'
          + 'border-radius:8px;font-size:13px;cursor:pointer;', 'Remove');
        del.setAttribute('aria-label', 'Remove this product from the comparison');

        del.addEventListener('click', function(){
          var at = slots.indexOf(sel);
          if (at !== -1) slots.splice(at, 1);
          picker.removeChild(rowEl);
          draw();
        });
        sel.addEventListener('change', draw);

        rowEl.appendChild(sel); rowEl.appendChild(del);
        picker.appendChild(rowEl);
        slots.push(sel);
      }

      function resetSlots(){
        picker.innerHTML = ''; slots = [];
        addSlot(0); addSlot(1);
        draw();
      }

      catSel.sel.addEventListener('change', resetSlots);
      addBtn.addEventListener('click', function(){ addSlot(null); draw(); });
      resetSlots();
      return panel;
    }

    var out = el('div', 'margin-top:6px;'); out.id='msh-compare-out'; wrap.appendChild(out);
    wrap.appendChild(differentialPanel());
    MOUNT.innerHTML = ''; MOUNT.appendChild(wrap);

    function runCompare(theirsOverride){
      if (theirsOverride != null) inp2.value = theirsOverride;
      if (!PDETAIL_READY){
        out.innerHTML = '<div style="padding:14px 4px;font-size:13.5px;color:#39424d;">Loading product specifications from each supplier’s own pages… the comparison opens on its own in a moment.</div>';
        pdetailP.then(function(){ runCompare(); });
        return;
      }
      var typedMine = inp.value.trim();
      var typedTheirs = inp2.value.trim();
      var mine = resolveMine();
      var theirs = null, autoSuggested = false;
      if (mine){
        if (typedTheirs){
          /* Same-speciality rivals first; a product typed in full from outside
             them is still found by the fallback inside resolveByCodeOrName. */
          theirs = resolveByCodeOrName(typedTheirs, rivalsOf(mine, selSup2.sel.value));
        }
        if (!theirs && !typedTheirs){
          var comps0 = competitorsOf(mine, selSup2.sel.value);
          if (comps0.length){ theirs = comps0[0]; autoSuggested = true; }
        }
      }
      out.innerHTML = compare(mine, theirs, selAng.sel.value, edgeInp.value.trim(), typedMine, selSup.sel.value, typedTheirs, selSup2.sel.value, autoSuggested);
      addCopy(out);
      var hb = out.querySelector('#msh-handoff');
      if (hb){
        hb.addEventListener('click', function(){
          var payload = { company: hb.getAttribute('data-supplier'), product: hb.getAttribute('data-product'), edge: edgeInp.value.trim(), ts: Date.now() };
          try { localStorage.setItem('mshPrepHandoff', JSON.stringify(payload)); } catch(e){}
          try { window.dispatchEvent(new CustomEvent('msh-prep-handoff', { detail: payload })); } catch(e){}
        });
      }
      out.querySelectorAll('.msh-cmp-other').forEach(function(a){
        a.addEventListener('click', function(ev){
          ev.preventDefault();
          runCompare(a.getAttribute('data-name') + '  ·  ' + a.getAttribute('data-supplier'));
        });
      });
      out.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
    btn.addEventListener('click', function(){ runCompare(); });

    function link(text, id){ return '<a href="/?page_id=' + id + '" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;">' + text + '</a>'; }
    function lookupUrl(name){ return 'https://pilot.supplychain.nhs.uk/search?query=' + encodeURIComponent(String(name).replace(/\s*\(.*?\)\s*/g,' ').trim()); }
    var GENERIC_WORDS = { 'system':1,'safety':1,'products':1,'medical':1,'range':1,'solution':1,'solutions':1,'products':1,'closed':1,'sterile':1,'single':1,'device':1,'plus':1,'ultra':1,'flex':1,'select':1,'advance':1,'advanced':1 };
    function sigTokens(name){
      return (String(name).toLowerCase().match(/[a-z]{5,}/g) || []).filter(function(w){ return !GENERIC_WORDS[w]; });
    }
    function specOverlap(a, b){ var n = 0; (a || []).forEach(function(x){ if ((b || []).indexOf(x) !== -1) n++; }); return n; }
    // Like-for-like: same device TYPE (category) only. Speciality is used to RANK
    // within the same type, never to pull in unrelated categories. If the product
    // has no recognised type, fall back to a shared distinctive product-name word.
    /* supFilter: the company chosen under "Their company". It is applied
       BEFORE ranking and the cut to 12, never after (30/09/2026). Before this
       the auto-pick ignored the choice entirely: Cosmopor E with Coloplast
       chosen came back as Leukomed (Essity), although ten Coloplast dressings
       are tracked. Filtering after the slice would lose the chosen company
       whenever it ranked 13th or lower. */
    /* CATEGORY FIRST, THEN WORDS (30/09/2026). Found on HARTMANN's
       HydroClean Advance, a debridement dressing: every suggested rival was a
       dressing that merely shared generic words with it (honey, silver, contact
       layers). Where the Differentiator holds the product's category, rivals
       in that same category now come first, same product type ahead of the
       rest, ranked by the word overlap below. The word-matched list follows
       them unchanged, so a product with no held category, or a chosen company
       with nothing in that category, is suggested exactly as before.
       catsOf() reads the category of each of the product's own catalogue
       lines (only this supplier's lines, never another company's line a
       grouped search returned) and of its name. catOf() is the category most
       of them carry, and a rival must have the same one: a row the
       Differentiator also files in a second category does not qualify on the
       second one (Aero's first-aid plasters and a GBUK luer needle carry
       wound:deb as a second category, and came up for HydroClean Advance
       when any category counted). */
    function catsOf(p){
      if (p._cats) return p._cats;
      var tally = {}, d = detailFor(p), s = SUPOBJ[p.supplier];
      ((d && d.items) || []).forEach(function(it){
        if (!it || (s && !lineIsSuppliers(it, s))) return;
        (PCAT_NPC[it.npc] || []).forEach(function(c){ tally[c] = (tally[c] || 0) + 1; });
      });
      (PCAT_NAME[p.supplier + '|' + nk(p.name)] || []).forEach(function(c){ tally[c] = (tally[c] || 0) + 1; });
      p._cats = tally;
      return tally;
    }
    function catOf(p){
      var t = catsOf(p), best = '';
      Object.keys(t).sort().forEach(function(c){ if (!best || t[c] > t[best]) best = c; });
      return best;
    }
    function competitorsOf(mine, supFilter){
      var seen = {}, out = [];
      var S = specContext(mine);
      function add(p){ var k = p.name + '|' + p.supplier; if (p.supplier !== mine.supplier && (!supFilter || p.supplier === supFilter) && !seen[k] && sharesSpec(p, S, true)){ seen[k] = 1; out.push(p); } }
      // Rank the closest like-for-like first: overlap of 8-char word stems from the
      // product name + its live catalogue description (e.g. Pahacel [ORC] ranks
      // Surgicel [ORC] above a flowable matrix), then cached detail, then speciality.
      function stems(p){
        var d = detailFor(p);
        var txt = p.name + ' ' + ((d && d.items && d.items[0] && d.items[0].desc) || '');
        var o = {}; (txt.toLowerCase().match(/[a-z]{5,}/g) || []).forEach(function(w){ o[w.slice(0, 8)] = 1; });
        return o;
      }
      var myStems = stems(mine);
      function score(p){
        var n = 0, s = stems(p);
        for (var k in s){ if (myStems[k]) n++; }
        return n * 10 + (detailFor(p) ? 5 : 0) + specOverlap(mine.specs, p.specs);
      }
      var myCat = catOf(mine);
      if (myCat){
        var inCat = PRODUCTS.filter(function(p){ return p.supplier !== mine.supplier && (!supFilter || p.supplier === supFilter) && catOf(p) === myCat; });
        function rankC(p){ return (mine.type && p.type === mine.type ? 100000 : 0) + score(p); }
        inCat.sort(function(a, b){ return rankC(b) - rankC(a); });
        /* General theatre consumables holds everything from gloves to sutures, so
           the category alone says nothing there: keep to the same type. */
        if (myCat === 'theatres:theatre' && mine.type) inCat = inCat.filter(function(p){ return p.type === mine.type; });
        inCat.forEach(add);
      }
      if (mine.type){
        var same = PRODUCTS.filter(function(p){ return p.supplier !== mine.supplier && p.type === mine.type && (!supFilter || p.supplier === supFilter); });
        same.sort(function(a, b){ return score(b) - score(a); });
        same.forEach(add);
      } else {
        var mt = sigTokens(mine.name);
        if (mt.length){
          PRODUCTS.forEach(function(p){
            if (p.supplier === mine.supplier) return;
            if (sigTokens(p.name).some(function(w){ return mt.indexOf(w) !== -1; })) add(p);
          });
        }
      }
      /* EVERY MATCH, NO CAP (Lou, 04/11/2026: "I need all the matches pulling
         through, that's the whole point"). No per-supplier limit and no length
         cut. A product with a known type is matched on that type, so when same-
         type rivals exist only they are returned (MoliCare Bed Mat 5D gets every
         underpad, not hospital beds that merely share its category). Named
         suppliers rank before captured ranges, so a reseller's "Ethicon Prolene"
         cannot push out Medtronic. */
      if (mine.type && out.some(function(p){ return p.type === mine.type; }))
        out = out.filter(function(p){ return p.type === mine.type; });
      var ranked = out.map(function(p, i){ return [p.fromRange ? 1 : 0, i, p]; });
      ranked.sort(function(a, b){ return a[0] - b[0] || a[1] - b[1]; });
      return ranked.map(function(x){ return x[2]; });
    }

    function thumbImg(d, px){
      var it = d && d.items && d.items.filter(function(x){ return x.img; })[0];
      if (!it) return '';
      return '<img src="' + esc(it.img) + '" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.style.display=\'none\'" style="width:' + px + 'px;height:' + px + 'px;object-fit:contain;background:#fff;border:1px solid ' + LINE + ';border-radius:6px;flex:0 0 auto;">';
    }

    // Supplier frameworks are supplier-level facts; only attribute one to a product
    // when the product's own category appears in the framework name — never imply a
    // haemostat is "on" the supplier's cannula framework.
    function fwFor(p){
      if (!p.framework) return '';
      var f = p.framework.toLowerCase();
      if (p.type && f.indexOf(p.type) !== -1) return p.framework;
      var toks = (p.name.toLowerCase().match(/[a-z]{5,}/g) || []);
      for (var i = 0; i < toks.length; i++){ if (f.indexOf(toks[i]) !== -1) return p.framework; }
      return '';
    }
    function row(p, mine){
      var hl = mine ? 'background:#fbeef0;font-weight:600;' : '';
      var kpt = kp(p);
      var d = detailFor(p);
      var li = liveItem(d);
      var prodCell = '<div style="display:flex;align-items:center;gap:8px;">' + thumbImg(d, 30) + '<span>' + esc(p.name) + (mine ? ' <span style="color:' + OX + ';font-size:11px;">(you)</span>' : '') + '</span></div>';
      var codeCell;
      if (li){
        codeCell = '<span style="font-family:ui-monospace,Menlo,monospace;font-size:12px;">NPC ' + esc(li.npc) + (li.mpc ? ' · ' + esc(li.mpc) : '') + '</span>'
          + (d.items.length > 1 ? '<span style="color:#6f6b5e;font-size:11px;"> +' + (d.items.length - 1) + ' packs</span>' : '')
          + '<br><a href="' + lookupUrl(p.name) + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;font-size:11px;">all codes &#8599;</a>';
      } else if (p.code){
        codeCell = esc(p.code);
      } else if (NOTCAT[nk(p.name)]){
        codeCell = '<span style="color:#6f6b5e;font-size:11.5px;font-style:italic;">not a catalogue line — ' + esc(NOTCAT[nk(p.name)].reason) + '</span>';
      } else {
        codeCell = '<a href="' + lookupUrl(p.name) + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;">look up &#8599;</a>';
      }
      return '<tr style="' + hl + 'border-bottom:1px solid ' + LINE + ';vertical-align:top;">'
        + '<td style="padding:7px 9px;">' + prodCell + '</td>'
        + '<td style="padding:7px 9px;">' + esc(p.supplier) + '</td>'
        + '<td style="padding:7px 9px;color:#5a6470;font-size:12.5px;">' + (fwFor(p) ? esc(fwFor(p)) : '<span style="color:#6f6b5e;">—</span>') + '</td>'
        + '<td style="padding:7px 9px;color:#5a6470;">' + codeCell + '</td>'
        + '<td style="padding:7px 9px;color:#39424d;font-size:12.5px;">' + (kpt ? esc(kpt) : '<span style="color:#6f6b5e;">—</span>') + '</td></tr>';
    }

    function detailCard(p, mine){
      var d = detailFor(p); if (!d) return '';
      var items = d.items || []; if (!items.length) return '';
      var img = thumbImg(d, 74);
      var head = '<div style="display:flex;gap:12px;align-items:flex-start;">' + img
        + '<div style="min-width:0;"><div style="font-weight:800;font-size:14.5px;">' + esc(p.name) + (mine ? ' <span style="color:' + OX + ';font-size:11px;">(you)</span>' : '') + '</div>'
        + '<div style="font-size:12px;color:#6b7684;margin-top:1px;">' + esc(p.supplier) + '</div>'
        + '<div style="font-size:12.5px;color:#45505c;margin-top:4px;line-height:1.5;">' + esc(items[0].desc || '') + '</div></div></div>';
      var rows = items.slice(0,6).map(function(it){
        return '<tr style="border-top:1px solid ' + LINE + ';"><td style="padding:5px 8px;font-size:12px;color:#39424d;">' + esc(it.pack || '—') + '</td>'
          + '<td style="padding:5px 8px;font-family:ui-monospace,Menlo,monospace;font-size:11.5px;color:' + INK + ';">' + esc(it.npc) + (it.mpc ? ' <span style="color:#6f6b5e;">/ ' + esc(it.mpc) + '</span>' : '') + '</td>'
          + '<td style="padding:5px 8px;font-size:11px;">' + (it.status ? '<span style="color:#a24; font-weight:600;">' + esc(it.status) + '</span>' : '<span style="color:' + GRN + ';">live</span>') + '</td></tr>';
      }).join('');
      var table = '<div style="overflow-x:auto;margin-top:8px;"><table style="width:100%;border-collapse:collapse;min-width:320px;"><thead><tr style="text-align:left;color:#6f6b5e;font-size:10.5px;text-transform:uppercase;letter-spacing:.5px;"><th style="padding:2px 8px;">Pack</th><th style="padding:2px 8px;">NPC / MPC</th><th style="padding:2px 8px;">Status</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
      var more = d.items.length > 6 ? '<div style="font-size:11px;color:#6f6b5e;margin-top:4px;">+' + (d.items.length - 6) + ' more packs — <a href="' + lookupUrl(p.name) + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;">see all on NHS Supply Chain &#8599;</a></div>' : '';
      var bd = mine ? '2px solid ' + OX : '1px solid ' + LINE;
      return '<div style="background:#fff;border:' + bd + ';border-radius:10px;padding:12px 14px;">' + head + table + more + '</div>';
    }

    /* SIDE BY SIDE — yours and theirs, pictured, with their catalogue facts
       aligned so a rep reads ACROSS a row instead of holding two lists in their
       head. Added 06/08/2026: the head-to-head table put each product on its own
       ROW, which is the wrong axis for "what is actually different here", and the
       image was a 30px thumbnail.

       THE RULE THAT GOVERNS EVERY CELL: these attributes are derived from each
       product's own NHS Supply Chain catalogue description. An empty cell means
       THE CATALOGUE ENTRY DID NOT SAY SO — never that the product lacks the
       feature. Rendering silence as "no" would publish a false claim about
       somebody else's product on a paying page. It is also the whole reason this
       tool never reads as an attack: we state what each entry says, and let the
       difference speak. */
    var ATTRS = [
      { k: 'material',   label: 'Material' },
      { k: 'form',       label: 'Format' },
      { k: 'reg',        label: 'Regulatory status' },
      { k: 'latex',      label: 'Latex' },
      { k: 'silver',     label: 'Antimicrobial element', bool: true },
      { k: 'bloodctl',   label: 'Blood control',         bool: true },
      { k: 'needlefree', label: 'Needle-free connector',  bool: true },
      { k: 'tint',       label: 'Tinted',                 bool: true },
      { k: 'dehp',       label: 'DEHP present',           bool: true },
      { k: 'dehpfree',   label: 'DEHP-free',              bool: true }
    ];
    var NOTSTATED = '<span style="color:#6f6b5e;font-style:italic;">not stated in the catalogue entry</span>';

    function bigImg(d){
      var it = d && d.items && d.items.filter(function(x){ return x.img; })[0];
      if (!it) return '<div style="height:150px;display:flex;align-items:center;justify-content:center;background:#faf8f3;border:1px dashed ' + LINE + ';border-radius:8px;color:#6f6b5e;font-size:12px;text-align:center;padding:0 10px;">No catalogue image held<br>for this line</div>';
      return '<a href="' + esc(it.img) + '" target="_blank" rel="noopener"><img src="' + esc(it.img) + '" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.parentNode.innerHTML=\'\'" style="width:100%;height:150px;object-fit:contain;background:#fff;border:1px solid ' + LINE + ';border-radius:8px;"></a>';
    }

    function sideCol(p, isMine){
      var d = detailFor(p);
      var li = liveItem(d);
      var C = isMine ? MINE_C : THEIR_C;
      var label = isMine ? 'YOURS' : 'THEIRS';
      var who = isMine ? esc(p.supplier) : esc(p.supplier);
      var tag = '<span style="background:' + C + ';color:#fff;font-size:10px;font-weight:700;letter-spacing:.08em;border-radius:99px;padding:2px 9px;">' + label + '</span>';
      var h = '<div style="flex:1 1 240px;min-width:0;background:' + (isMine ? MINE_BG : THEIR_BG) + ';border:1px solid ' + C + ';border-top:3px solid ' + C + ';border-radius:10px;padding:12px;">';
      h += '<div style="margin-bottom:8px;">' + tag + '</div>';
      h += bigImg(d);
      h += '<div style="font-weight:800;font-size:15px;margin-top:9px;line-height:1.35;">' + esc(p.name) + '</div>';
      h += '<div style="font-size:12px;color:#6b7684;margin-top:2px;">' + esc(p.supplier) + '</div>';
      /* PROVENANCE, ON THE PRODUCT ITSELF. A range product came off the
         company's own website, not the procurement record, and the coverage note
         above promises it is marked wherever it appears — so it is marked here,
         beside the name, not only in the small print. */
      if (p.fromRange){
        h += '<div style="margin-top:6px;font-size:11px;color:#6b7684;background:#fff;border:1px dashed ' + LINE + ';border-radius:7px;padding:4px 8px;line-height:1.45;">'
          + '<b>Company’s own range</b>' + (p.division ? ' &middot; ' + esc(p.division) : '')
          + '<br>From ' + esc(p.supplier) + '’s own website, not the NHS Supply Chain record. No catalogue line is claimed for it.</div>';
      }
      if (d && d.items && d.items[0] && d.items[0].desc){
        h += '<div style="font-size:12.5px;color:#45505c;margin-top:6px;line-height:1.5;">' + esc(d.items[0].desc) + '</div>';
      }
      if (li){
        h += '<div style="margin-top:8px;font-family:ui-monospace,Menlo,monospace;font-size:11.5px;color:' + INK + ';">NPC ' + esc(li.npc) + (li.mpc ? '<br><span style="color:#6f6b5e;">MPC ' + esc(li.mpc) + '</span>' : '') + '</div>';
        h += '<div style="font-size:11.5px;color:#5a6470;margin-top:4px;">' + (d.items.length) + ' pack variant' + (d.items.length === 1 ? '' : 's') + ' · ' +
          (d.items.some(function(it){ return it.status; })
            ? '<span style="color:#a24;font-weight:600;">a pack shows a status change</span>'
            : '<span style="color:' + GRN + ';">all live</span>') + '</div>';
        h += '<div style="margin-top:5px;"><a href="' + lookupUrl(p.name) + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;font-size:11.5px;">all codes on NHS Supply Chain &#8599;</a></div>';
      } else {
        h += '<div style="margin-top:8px;font-size:11.5px;color:#6f6b5e;">' +
          (NOTCAT[nk(p.name)] ? 'Not a catalogue line — ' + esc(NOTCAT[nk(p.name)].reason)
                              : 'No live catalogue detail held for this line yet.') + '</div>';
      }
      if (fwFor(p)) h += '<div style="margin-top:7px;font-size:11.5px;color:#5a6470;">On framework: ' + esc(fwFor(p)) + '</div>';
      /* THE SUPPLIER'S OWN PRODUCT PAGE — a third, additive source, distinct
         from the NHS Supply Chain catalogue detail above and the range
         listing's fromRange note. Never shown as though it came from the
         catalogue: its own label, its own URL, its own captured date. An
         absent entry changes nothing else on the card — this only ever adds. */
      h += ownPageBlock(p);
      return h + '</div>';
    }

    function ddmm(s){ var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s||'')); return m ? (m[3] + '/' + m[2] + '/' + m[1]) : (s || ''); }

    function ownPageBlock(p){
      var pd = pdetailFor(p);
      if (!pd) return '';
      var descShort = pd.description ? (pd.description.length > 320 ? pd.description.slice(0, 320) + '…' : pd.description) : '';
      var h2 = '<div style="margin-top:8px;padding:8px 10px;background:#fff;border:1px dashed ' + LINE + ';border-radius:7px;">'
        + '<div style="font-size:10.5px;font-weight:700;text-transform:uppercase;letter-spacing:.6px;color:#6f6b5e;">From ' + esc(p.supplier) + '’s own product page</div>';
      if (descShort) h2 += '<div style="font-size:12px;color:#39424d;margin-top:4px;line-height:1.5;">' + esc(descShort) + '</div>';
      if (pd.features && pd.features.length){
        h2 += '<ul style="margin:5px 0 0;padding-left:16px;font-size:11.5px;color:#45505c;line-height:1.5;">'
          + pd.features.slice(0, 5).map(function(f){ return '<li>' + esc(f) + '</li>'; }).join('') + '</ul>';
      }
      if (pd.image){
        h2 += '<div style="margin-top:6px;"><img src="' + esc(pd.image) + '" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.style.display=\'none\'" style="max-width:100%;max-height:110px;object-fit:contain;background:#fff;border:1px solid ' + LINE + ';border-radius:6px;"></div>';
      }
      h2 += '<div style="margin-top:5px;font-size:10.5px;color:#6f6b5e;">'
        + (pd.parsed === 'heuristic' ? 'Read from the page text, not a structured product record — ' : '')
        + 'captured ' + esc(ddmm(pd.capturedDate)) + ' &middot; <a href="' + esc(pd.sourceUrl) + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;">source &#8599;</a></div>'
        + '</div>';
      if (pd.changedSince && pd.changedSince.changed && pd.changedSince.changed.length){
        h2 += '<div style="margin-top:6px;padding:7px 10px;background:' + SOFT + ';border:1px dashed ' + GOLD + ';border-radius:7px;font-size:11.5px;color:#7a5b14;line-height:1.5;">'
          + '<b>Updated:</b> ' + esc(p.supplier) + ' changed this page’s ' + esc(pd.changedSince.changed.join(', '))
          + ' since ' + esc(ddmm(pd.changedSince.date)) + '.</div>';
      }
      return h2;
    }

    /* SUPPLIER-PAGE SPECIFICATIONS — a SECOND table, under the catalogue one,
       sourced only from each product's own manufacturer page (the `specs` block
       on supplier-product-detail.json). Kept deliberately separate from the
       catalogue-attribute table above it: that one is derived from NHS Supply
       Chain's description, this one is the supplier's own words. Same honest
       empty-state discipline, different wording, so a reader never confuses
       "the catalogue was silent" with "the supplier's own page didn't say".
       Design: 04-WOUND-CARE-SPEC-SCHEMA.md section 5. Gate: test_product_specs.py. */
    var SPEC_FIELDS = [
      { k: 'sizesAvailable',    label: 'Sizes available' },
      { k: 'wearTime',          label: 'Wear time' },
      { k: 'exudateLevel',      label: 'Exudate level' },
      { k: 'packSize',          label: 'Pack size' },
      { k: 'material',          label: 'Material' },
      { k: 'waterproof',        label: 'Waterproof / showerproof' },
      { k: 'sterility',         label: 'Sterility' },
      { k: 'clinicalClaims',    label: 'Clinical claims', list: true },
      { k: 'latexFree',         label: 'Latex-free' },
      { k: 'antimicrobial',     label: 'Antimicrobial' },
      { k: 'contraindications', label: 'Contraindications' }
    ];

    var SPECGAP = '<span style="font-size:11px;color:#6f6b5e;">*info not found</span>';

    function specsOf(p){
      var pd = pdetailFor(p);
      return (pd && pd.specs) ? pd.specs : null;
    }

    /* A value counts as stated only if it actually says something. null, '' and
       [] are all honest gaps and render as *info not found — never as a dash the
       reader might read as "no, it doesn't have that". */
    function specStated(v){
      if (v === null || v === undefined) return false;
      if (Object.prototype.toString.call(v) === '[object Array]') return v.length > 0;
      return String(v).trim() !== '';
    }

    function specCell(v, isList){
      if (!specStated(v)) return SPECGAP;
      if (isList || Object.prototype.toString.call(v) === '[object Array]'){
        var arr = [].concat(v);
        /* Each claim on its own line — merging them into one paragraph would
           blur which claim is which, and these are the sentences a rep repeats. */
        return '<ul style="margin:0;padding-left:15px;line-height:1.5;">'
          + arr.map(function(c){ return '<li>' + esc(c) + '</li>'; }).join('') + '</ul>';
      }
      return esc(v);
    }

    /* Capture date + source link, once per product column — the same attribution
       pattern ownPageBlock() already uses, in the place readers expect it. Every
       spec in a column comes from that one page, read on that one date. */
    function specSourceLine(p){
      var pd = pdetailFor(p);
      if (!pd) return '';
      /* The specs carry their own capture date and URL where the record has
         been re-crawled since they were read. A later crawl that collected the
         description but never looked at these fields must not lend them its
         date - the figures below were measured on the day the spec sweep read
         that page, and that is the day shown. */
      var sp = pd.specs || {};
      var when = sp._capturedDate || pd.capturedDate;
      var where = sp._sourceUrl || pd.sourceUrl;
      return '<div style="font-weight:400;font-size:10px;opacity:.9;margin-top:2px;">captured '
        + esc(ddmm(when)) + ' &middot; <a href="' + esc(where)
        + '" target="_blank" rel="noopener" style="color:#fff;text-decoration:underline;">source &#8599;</a></div>';
    }


    /* ================================================================
       EVERY SOURCE WE HOLD — the multi-source dossier for one product.

       Built by scripts/build_product_dossiers.py. One record per product,
       gathering every file the Hub holds that says anything about it, with
       the source named against every single value.

       THE SOURCES ARE SHOWN TOGETHER, NOT MERGED. Where the manufacturer's
       page says "up to 7 days" and NHS Supply Chain's clinical matrix says
       "-", both are printed with their own attribution. Picking a winner
       would invent a fact neither source states, and the disagreement is
       precisely what a rep needs to see before quoting a number to a
       clinician.

       SCOPE IS NOT DECORATION. A value marked "range" was measured by NHS
       Supply Chain on a NAMED VARIANT in this product's range, not on this
       product. It is shown because it is the best evidence available for
       that range, and it is labelled every single time so it can never be
       read as this product's own figure.
       ================================================================ */
    var DOSSIER_KIND = {
      independent:  { label: 'NHS-authored',  c: '#2E6B3E', bg: '#eef5f0',
                      note: 'NHS Supply Chain measured every supplier in the category the same way. The only like-for-like source here.' },
      catalogue:    { label: 'NHS catalogue', c: '#2A5A6B', bg: '#eff5f7',
                      note: 'What NHS Supply Chain lists and how it is packed — a fact about the listing, not a measurement.' },
      tariff:       { label: 'Drug Tariff',   c: '#6B4A2A', bg: '#f6f1ea',
                      note: 'NHSBSA Part IX — what is reimbursable in primary care and at what price.' },
      // 'Supplier's page', not 'Manufacturer' (29/09/2026): resellers such as
      // Farla Medical and Intus publish other makers' products (IV3000, Tegaderm,
      // DreamStation), and nothing on record marks which supplier resells.
      manufacturer: { label: 'Supplier’s page', c: '#6B2A34', bg: '#fbf3f4',
                      note: 'The supplier’s own product page: the manufacturer’s words where it makes the product, a reseller’s where it sells another maker’s. Not independently verified.' },
      regulatory:   { label: 'MHRA',          c: '#7a5b14', bg: '#f7f5ef',
                      note: 'MHRA field safety notices and alerts.' }
    };

    function dossierFor(p){
      return DOSSIERS[p.supplier + '|' + nk(p.name)] || DOSSIERS[p.supplier + '|' + pk(p.name)] || null;
    }

    function kindOf(dos, sid){
      var s = dos.sources[sid];
      return (s && DOSSIER_KIND[s.kind]) ? s.kind : 'manufacturer';
    }

    function sourceBadge(dos, sid, scope){
      var s = dos.sources[sid] || {};
      var k = DOSSIER_KIND[kindOf(dos, sid)];
      var name = s.name || sid;
      var extra = s.detail ? ' &middot; ' + esc(s.detail) : '';
      var when = s.issued || s.specsCaptured || s.captured || s.asOf;
      var badge = '<span style="display:inline-block;padding:1px 6px;border-radius:4px;'
        + 'font-size:9.5px;font-weight:800;text-transform:uppercase;letter-spacing:.4px;'
        + 'color:#fff;background:' + k.c + ';">' + k.label + '</span>';
      /* Said every time, not once at the top: a reader scanning one row must
         not have to remember a legend to know what they are looking at. */
      var range = scope === 'family'
        ? ' <span style="color:#8a6d00;font-weight:700;">range, not this exact product</span>'
        : '';
      return '<div style="font-size:10.5px;color:#6f6b5e;margin-top:2px;">' + badge + ' '
        + esc(name) + extra + (when ? ' &middot; ' + esc(ddmm(when)) : '') + range
        + (s.url ? ' &middot; <a href="' + esc(s.url) + '" target="_blank" rel="noopener" '
            + 'style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;">source &#8599;</a>' : '')
        + '</div>';
    }

    function dossierBlock(p){
      var dos = dossierFor(p);
      if (!dos) return '';
      var fields = dos.fields || {};
      var names = [];
      for (var f in fields){ if (Object.prototype.hasOwnProperty.call(fields, f)) names.push(f); }
      if (!names.length) return '';

      var kinds = {};
      for (var sid in dos.sources){
        if (Object.prototype.hasOwnProperty.call(dos.sources, sid)) kinds[kindOf(dos, sid)] = 1;
      }
      var kindList = [];
      for (var k in kinds){ if (Object.prototype.hasOwnProperty.call(kinds, k)) kindList.push(k); }

      var rows = '';
      for (var i = 0; i < names.length; i++){
        var field = names[i], obs = fields[field];
        var vals = '';
        for (var j = 0; j < obs.length; j++){
          var ob = obs[j];
          vals += '<div style="' + (j ? 'margin-top:9px;padding-top:9px;border-top:1px dotted ' + LINE + ';' : '') + '">'
            + '<div style="font-size:12.5px;color:#39424d;line-height:1.5;">' + esc(ob.value) + '</div>'
            + (ob.variant ? '<div style="font-size:10.5px;color:#6b7684;margin-top:1px;">measured on: '
                + esc(ob.variant) + (ob.npc ? ' &middot; ' + esc(ob.npc) : '') + '</div>' : '')
            + sourceBadge(dos, ob.source, ob.scope) + '</div>';
        }
        /* Two sources answering the same field is worth flagging even when they
           agree — "both said it" is stronger evidence than "one said it". */
        var multi = obs.length > 1;
        rows += '<tr style="border-top:1px solid ' + LINE + ';vertical-align:top;'
          + (multi ? 'background:#fcfaf5;' : '') + '">'
          + '<th scope="row" style="padding:8px 10px;font-size:12px;color:#6b7684;text-align:left;'
          + 'font-weight:600;width:220px;">' + esc(field)
          + (multi ? '<div style="font-size:10px;color:#0B1C33;font-weight:700;margin-top:2px;">'
              + obs.length + ' sources</div>' : '') + '</th>'
          + '<td style="padding:8px 10px;">' + vals + '</td></tr>';
      }

      var legend = '';
      for (var n = 0; n < kindList.length; n++){
        var kk = DOSSIER_KIND[kindList[n]];
        legend += '<div style="margin-top:4px;"><span style="display:inline-block;padding:1px 6px;'
          + 'border-radius:4px;font-size:9.5px;font-weight:800;text-transform:uppercase;'
          + 'letter-spacing:.4px;color:#fff;background:' + kk.c + ';">' + kk.label + '</span> '
          + '<span style="font-size:11.5px;color:#5a4a20;">' + kk.note + '</span></div>';
      }

      var codes = (dos.npc && dos.npc.length)
        ? '<div style="font-size:11.5px;color:#6b7684;margin-top:4px;">NHS Supply Chain codes on this record: '
          + dos.npc.slice(0, 12).map(esc).join(', ')
          + (dos.npc.length > 12 ? ' and ' + (dos.npc.length - 12) + ' more' : '') + '</div>'
        : '';

      return '<details style="margin-top:14px;border:1px solid ' + LINE + ';border-radius:10px;background:#fff;">'
        + '<summary style="padding:10px 12px;cursor:pointer;font-size:12.5px;font-weight:700;color:' + INK + ';">'
        + 'Every source we hold on ' + esc(dos.name)
        + ' <span style="font-weight:400;color:#6f6b5e;">&mdash; ' + kindList.length
        + (kindList.length === 1 ? ' kind of source, ' : ' kinds of source, ')
        + names.length + ' fields</span></summary>'
        + '<div style="padding:0 12px 12px;">'
        + '<div style="padding:10px 12px;background:' + SOFT + ';border:1px dashed ' + GOLD
        + ';border-radius:8px;margin-bottom:10px;">'
        + '<div style="font-size:12px;color:#5a4a20;line-height:1.55;">'
        + '<strong>These sources are shown side by side, never merged.</strong> Where two disagree, '
        + 'both are printed with their own attribution &mdash; the disagreement is the intelligence. '
        + 'Anything marked <em>range, not this exact product</em> was measured on a named variant in '
        + 'this range, not on this product.</div>' + legend + codes + '</div>'
        + '<table style="width:100%;border-collapse:collapse;">' + rows + '</table></div></details>';
    }

    function specsBlock(mine, theirs){
      var ms = specsOf(mine), ts = specsOf(theirs);
      if (!ms && !ts) return '';               // neither page swept — add nothing

      var rows = '', shown = 0;
      for (var i = 0; i < SPEC_FIELDS.length; i++){
        var f = SPEC_FIELDS[i];
        var mv = ms ? ms[f.k] : null, tv = ts ? ts[f.k] : null;
        /* Same "don't pad the page" rule the catalogue table follows: a row where
           neither supplier says anything teaches nothing. */
        if (!specStated(mv) && !specStated(tv)) continue;
        shown++;
        rows += '<tr style="border-top:1px solid ' + LINE + ';vertical-align:top;">'
          + '<td style="padding:7px 10px;font-size:12px;color:#6b7684;white-space:nowrap;">' + esc(f.label) + '</td>'
          + '<td style="padding:7px 10px;font-size:12.5px;color:#39424d;">' + specCell(mv, f.list) + '</td>'
          + '<td style="padding:7px 10px;font-size:12.5px;color:#39424d;">' + specCell(tv, f.list) + '</td></tr>';
      }
      if (!shown) return '';

      /* THE STANDING ATTRIBUTION PARAGRAPH — printed once, above the table, never
         per cell. Mandatory: test_product_specs.py fails the build without it.
         This is what stops a member reading supplier marketing copy as a
         head-to-head test result. */
      var standing = '<div style="margin-top:14px;padding:10px 12px;background:' + SOFT + ';border:1px dashed ' + GOLD + ';border-radius:8px;font-size:12px;color:#5a4a20;line-height:1.55;">'
        + 'These are <strong>manufacturer claims shown side by side, not a like-for-like test.</strong> '
        + 'Absorbency, wear time and clinical claims are each supplier&rsquo;s own wording, captured from their own product page '
        + 'on the date shown &mdash; test methods differ between suppliers and these figures are '
        + '<strong>not independently verified</strong>. Confirm against the manufacturer&rsquo;s IFU before quoting anything clinically.</div>';

      return standing
        + '<div style="overflow-x:auto;margin-top:8px;"><table style="width:100%;border-collapse:collapse;min-width:420px;background:#fff;border:1px solid ' + LINE + ';border-radius:10px;">'
        + '<thead><tr style="text-align:left;background:' + SOFT + ';">'
        + '<th style="padding:8px 10px;font-size:10.5px;text-transform:uppercase;letter-spacing:.5px;color:#6f6b5e;">From the supplier&rsquo;s own page</th>'
        + '<th style="padding:8px 10px;font-size:11.5px;color:#fff;background:' + MINE_C + ';">' + esc(mine.name) + ' <span style="font-weight:400;opacity:.85;">(you)</span>' + specSourceLine(mine) + '</th>'
        + '<th style="padding:8px 10px;font-size:11.5px;color:#fff;background:' + THEIR_C + ';">' + esc(theirs.name) + specSourceLine(theirs) + '</th></tr></thead><tbody>'
        + rows + '</tbody></table></div>'
        + '<div style="font-size:11.5px;color:#6f6b5e;margin-top:6px;">'
        + '<em>*info not found</em> means that supplier&rsquo;s own product page does not state it &mdash; '
        + '<strong>not</strong> that the product lacks it, and not the same gap as &ldquo;not stated in the catalogue entry&rdquo; above.</div>';
    }

    function sideBySide(mine, theirs, myA, theirA){
      var h = '<div style="display:flex;gap:12px;flex-wrap:wrap;margin:10px 0 0;">'
        + sideCol(mine, true) + sideCol(theirs, false) + '</div>';

      // Aligned attribute rows. A row is shown only when at least one side says
      // something — an all-silent row teaches nothing and pads the page.
      var rows = '';
      for (var i = 0; i < ATTRS.length; i++){
        var a = ATTRS[i];
        var mv = shownAttr(myA, a.k), tv = shownAttr(theirA, a.k);
        if (!mv && !tv) continue;
        var mTxt, tTxt;
        if (a.bool){
          /* A bool attribute may carry a partial-range sentence instead of true
             (the antimicrobial element: attrsOf). Show that sentence, never
             a bare "Stated", so a range is never read as the whole product. */
          mTxt = mv === true ? 'Stated' : (mv ? esc(mv) : NOTSTATED);
          tTxt = tv === true ? 'Stated' : (tv ? esc(tv) : NOTSTATED);
        } else {
          mTxt = mv ? esc(mv) : NOTSTATED;
          tTxt = tv ? esc(tv) : NOTSTATED;
          /* (a partial range already reads "X — on N of M catalogue pack lines only") */
        }
        var differs = !!mv && !!tv && mv !== tv;
        var bg = differs ? 'background:#fbf6ec;' : '';
        rows += '<tr style="' + bg + 'border-top:1px solid ' + LINE + ';vertical-align:top;">'
          + '<td style="padding:7px 10px;font-size:12px;color:#6b7684;white-space:nowrap;">' + esc(a.label)
          + (differs ? ' <span title="These differ" style="color:' + OX + ';font-weight:700;">&#9670;</span>' : '') + '</td>'
          + '<td style="padding:7px 10px;font-size:12.5px;color:#39424d;' + (differs ? 'font-weight:600;' : '') + '">' + mTxt + '</td>'
          + '<td style="padding:7px 10px;font-size:12.5px;color:#39424d;' + (differs ? 'font-weight:600;' : '') + '">' + tTxt + '</td></tr>';
      }
      if (!rows){
        h += '<div style="margin-top:10px;font-size:13px;color:#39424d;background:#fff;border:1px solid ' + LINE + ';border-radius:10px;padding:12px 14px;">'
          + 'Neither catalogue entry states a material, format or regulatory detail we can line up, so there is no spec table to show. '
          + 'That is a gap in the published descriptions, not a finding about either product — compare on service, training, price and supply instead.</div>';
        return h + specsBlock(mine, theirs) + dossierBlock(mine) + dossierBlock(theirs);
      }
      h += '<div style="overflow-x:auto;margin-top:10px;"><table style="width:100%;border-collapse:collapse;min-width:420px;background:#fff;border:1px solid ' + LINE + ';border-radius:10px;">'
        + '<thead><tr style="text-align:left;background:' + SOFT + ';">'
        + '<th style="padding:8px 10px;font-size:10.5px;text-transform:uppercase;letter-spacing:.5px;color:#6f6b5e;">What</th>'
        + '<th style="padding:8px 10px;font-size:11.5px;color:#fff;background:' + MINE_C + ';">' + esc(mine.name) + ' <span style="font-weight:400;opacity:.85;">(you)</span></th>'
        + '<th style="padding:8px 10px;font-size:11.5px;color:#fff;background:' + THEIR_C + ';">' + esc(theirs.name) + '</th></tr></thead><tbody>'
        + rows + '</tbody></table></div>'
        + '<div style="font-size:11.5px;color:#6f6b5e;margin-top:6px;">&#9670; marks a stated difference. Every cell is taken from that product&rsquo;s own NHS Supply Chain '
        + 'catalogue description &mdash; &ldquo;not stated&rdquo; means the entry is silent, <strong>not</strong> that the product lacks it. '
        + 'Confirm against the manufacturer&rsquo;s IFU before you quote anything clinically.</div>';
      return h + specsBlock(mine, theirs) + dossierBlock(mine) + dossierBlock(theirs);
    }

    /* PROBING QUESTIONS — derived from the differences actually found, not a
       generic list. This is the coaching half of the tool: the procurement lead
       Lou spoke to on 06/08/2026 described a rep who knew his product start to
       finish and asked her not one question, and left with no next step. Each
       question carries WHY it works, because a question a rep does not
       understand is a question they will not ask well. */
    function probingQuestions(mine, theirs, myA, theirA, theirAlerts, theirSuspended){
      var qs = [];
      qs.push({ q: 'What are you using for this today, and what made you standardise on it?',
                why: 'You cannot reframe a decision until you know what drove it. It also tells you whether you are talking to the person who made it.' });

      if (myA && theirA && myA.material && theirA.material && myA.material !== theirA.material){
        if (/porcine|animal/.test(theirA.material) && /plant|oxidised|chitosan/.test(myA.material)){
          qs.push({ q: 'How do you currently handle patients who decline an animal-derived product?',
                    why: 'Opens the difference without naming it as a fault. If they have no process, you have found a real gap rather than won an argument.' });
        } else {
          qs.push({ q: 'Does the material make a practical difference to your team in this procedure?',
                    why: 'Lets them tell you whether the spec difference matters here. Sometimes it does not — better you learn that than pitch into it.' });
        }
      }
      if (myA && theirA && myA.reg && theirA.reg && myA.reg !== theirA.reg){
        qs.push({ q: 'For this indication, does your policy require a licensed medicine or is a biocide accepted?',
                  why: 'A policy question, not a product claim. If their policy already answers it, the decision makes itself and you never had to criticise anything.' });
      }
      if (myA && theirA && myA.latex && theirA.latex && myA.latex !== theirA.latex){
        qs.push({ q: 'How does your latex policy apply in this category — for staff as well as patients?',
                  why: 'Latex policy is usually trust-wide and written down. If it applies here, that is their rule doing the work, not your pitch.' });
      }
      if (theirAlerts && theirAlerts.length){
        qs.push({ q: 'How are you covering the current notice on that line — and what is your fallback if it runs longer?',
                  why: 'Quote the official alert and stop. A live notice is a supply problem you can help with; treating it as ammunition is how you lose the account.' });
      }
      if (theirSuspended){
        qs.push({ q: 'Has availability on that code been steady for you recently?',
                  why: 'Lets them raise the supply issue themselves. Far stronger than you announcing it.' });
      }
      qs.push({ q: 'If we did nothing differently, what would this cost you over the next year — in money, time or incidents?',
                why: 'Builds the value case in their numbers, not yours. Everything you put in the Value Case Calculator should come from this answer.' });
      qs.push({ q: 'Who else would need to be comfortable before this could change?',
                why: 'Surfaces the stakeholders you have not met. Ask it early — finding out at the end that a committee sign-off exists is how deals stall.' });
      qs.push({ q: 'What would have to be true for you to trial an alternative?',
                why: 'Turns a no into a specification. Whatever they say is your actual close.' });

      return '<ol style="margin:6px 0 0;padding-left:20px;">' + qs.map(function(x){
        return '<li style="margin:0 0 9px;"><strong>' + esc(x.q) + '</strong>'
          + '<div style="font-size:12.5px;color:#6b7684;margin-top:2px;line-height:1.55;">' + esc(x.why) + '</div></li>';
      }).join('') + '</ol>';
    }

    function objection(mine, theirs){
      var edge = kp(mine) || (mine.voice && mine.voice.angle) || 'your product’s strength';
      var c = theirs ? theirs.name + ' (' + theirs.supplier + ')' : 'their current product';
      return 'Handle it the MSTP way — <strong>Acknowledge &rarr; Reframe &rarr; One more question</strong>:'
        + '<ul style="margin:4px 0 0;padding-left:18px;">'
        + '<li><strong>Acknowledge:</strong> “' + esc(c) + ' is a solid choice — I can see why you use it.”</li>'
        + '<li><strong>Reframe</strong> to your edge: ' + esc(edge) + (fwFor(mine) ? ' — and it’s on ' + esc(fwFor(mine)) + '.' : (detailFor(mine) ? ' — and it’s on the live NHS Supply Chain catalogue.' : '.')) + '</li>'
        + '<li><strong>One more question:</strong> think of one more question — your own, for this customer. What could you ask that moves them one step forward?</li>'
        + '</ul>';
    }

    function compare(mine, theirs, angle, edge, typedMine, chosenSupMine, typedTheirs, chosenSupTheirs, autoSuggested){
      if (!mine){
        if (typedMine){
          var mailSub = encodeURIComponent('Product request — Medical Sales Intelligence Hub');
          var mailBody = encodeURIComponent('Please add this product to the Product Comparison tool:\n\nProduct: ' + typedMine + '\nCompany: ' + (chosenSupMine || '(not selected)') + '\nAnything else useful (speciality, who sells it, a link):\n');
          return '<div style="background:#fbf3df;border:1px solid #e8d5a8;border-radius:10px;padding:14px 16px;font-size:14px;line-height:1.65;color:#7a5b14;">'
            + '<strong>“' + esc(typedMine) + '” isn’t tracked yet.</strong> Nothing here is guessed — products only appear once they’ve been verified against the live NHS Supply Chain catalogue and the suppliers’ own published information.'
            + '<div style="margin-top:8px;"><a href="mailto:louisehoult@elevateandthrive.uk?subject=' + mailSub + '&body=' + mailBody + '" style="display:inline-block;background:#6B2A34;color:#fff;border-radius:8px;padding:10px 18px;font-weight:700;font-size:13.5px;text-decoration:none;">Request this product &rarr;</a>'
            + '<span style="font-size:12.5px;color:#6f6b5e;margin-left:10px;">it goes through the same verification and is usually live within a working day</span></div></div>';
        }
        return '<div style="color:#8a6d00;font-size:14px;padding:8px 0;">Type your product above (start typing to pick from the list) and press Compare.</div>';
      }

      /* allComps stays market-wide: it sizes the category for the
         standardisation signal below, which is about the whole market, not the
         one company chosen. The "other products" line uses the chosen
         company's range when one is set. */
      var allComps = competitorsOf(mine);

      if (!theirs){
        var dMineOnly = detailFor(mine);
        var selfCard = dMineOnly ? ('<div style="margin-top:12px;max-width:360px;">' + detailCard(mine, true) + '</div>') : '';
        if (typedTheirs){
          var mailSub2 = encodeURIComponent('Product request — Medical Sales Intelligence Hub');
          var mailBody2 = encodeURIComponent('Please add this product to the Product Comparison tool, so I can compare it against ' + mine.name + ' (' + mine.supplier + '):\n\nProduct: ' + typedTheirs + '\nCompany: ' + (chosenSupTheirs || '(not selected)') + '\nAnything else useful (speciality, who sells it, a link):\n');
          return '<div style="font-size:13px;color:#6b7684;margin:6px 0 4px;">Your product: <strong>' + esc(mine.name) + '</strong> (' + esc(mine.supplier) + ')</div>'
            + '<div style="background:#fbf3df;border:1px solid #e8d5a8;border-radius:10px;padding:14px 16px;font-size:14px;line-height:1.65;color:#7a5b14;">'
            + '<strong>“' + esc(typedTheirs) + '” isn’t tracked yet.</strong> Nothing here is guessed — products only appear once they’ve been verified against the live NHS Supply Chain catalogue and the suppliers’ own published information.'
            + '<div style="margin-top:8px;"><a href="mailto:louisehoult@elevateandthrive.uk?subject=' + mailSub2 + '&body=' + mailBody2 + '" style="display:inline-block;background:#6B2A34;color:#fff;border-radius:8px;padding:10px 18px;font-weight:700;font-size:13.5px;text-decoration:none;">Request this product &rarr;</a>'
            + '<span style="font-size:12.5px;color:#6f6b5e;margin-left:10px;">it goes through the same verification and is usually live within a working day</span></div></div>'
            + selfCard;
        }
        if (chosenSupTheirs){
          return '<div style="font-size:13px;color:#6b7684;margin:6px 0 4px;">Your product: <strong>' + esc(mine.name) + '</strong> (' + esc(mine.supplier) + ')</div>'
            + '<div style="color:#8a6d00;font-size:14px;padding:12px 14px;background:#fbf3df;border:1px solid #e8d5a8;border-radius:10px;">We don’t track a ' + esc(mine.type || 'comparable product') + ' from <strong>' + esc(chosenSupTheirs) + '</strong> that compares with ' + esc(mine.name) + ', so there is nothing honest to put beside it. Set &ldquo;Their company&rdquo; back to any competitor for the closest match from another company, or type a specific product.</div>'
            + selfCard;
        }
        return '<div style="font-size:13px;color:#6b7684;margin:6px 0 4px;">Your product: <strong>' + esc(mine.name) + '</strong> (' + esc(mine.supplier) + ')</div>'
          + '<div style="color:#8a6d00;font-size:14px;padding:12px 14px;background:#fbf3df;border:1px solid #e8d5a8;border-radius:10px;">No tracked competitor products found for this product yet — type a specific rival above, or check the Supplier Intelligence search.</div>'
          + selfCard;
      }

      var h = '<div style="font-size:13px;color:#6b7684;margin:6px 0 2px;">Comparing <strong>' + esc(mine.name) + '</strong> (' + esc(mine.supplier) + ') against <strong>' + esc(theirs.name) + '</strong> (' + esc(theirs.supplier) + ')' + (mine.type ? ' · type: ' + esc(mine.type) : '') + '</div>';
      if (autoSuggested){
        h += '<div style="font-size:12.5px;color:#8a6d00;background:#fbf3df;border:1px solid #e8d5a8;border-radius:8px;padding:8px 12px;margin:4px 0 8px;">We picked <strong>' + esc(theirs.name) + '</strong> as your closest tracked match' + (chosenSupTheirs ? ' from ' + esc(chosenSupTheirs) : '') + '. Know exactly who you’re up against? Type their product into &ldquo;Compare against&rdquo; above and press Compare again.</div>';
      }

      /* THE DIFFERENTIAL — the primary output. Side by side, pictured, with each
         product's catalogue facts aligned so the difference can be read across a
         row. This replaced a five-column head-to-head table on 06/08/2026: that
         table put each product on its own ROW, which is the wrong axis for "what
         is actually different here", and it showed a 30px thumbnail.
         attrsOf is a hoisted function declaration, so calling it here is safe. */
      var myA0 = attrsOf(mine);
      var theirA0 = attrsOf(theirs);
      h += sideBySide(mine, theirs, myA0, theirA0);

      var dMine = detailFor(mine);
      function attrsOf(p){
        var d2 = detailFor(p); if (!d2 || !d2.items || !d2.items.length) return null;
        /* One catalogue line at a time, whole product only when every line
           agrees (productAttrs, top of file). */
        return productAttrs(d2.items, p.name);
      }
      function sameSteps(p){
        // "Like-for-like" is only ever true when both products carry the SAME
        // recognised device-type classification (mine.type / p.type) AND every
        // catalogue-derived attribute we hold matches. Never claim it on a
        // fallback name-match pairing (no recognised type) or on partial
        // attribute overlap — that is "similar", not "the same".
        if (!mine.type || !p.type || mine.type !== p.type) return false;
        var pa = attrsOf(p);
        if (!myA0 || !pa || !myA0.form || !pa.form || myA0.form !== pa.form) return false;
        // a range that is only partly stated on any of these is not a straight swap
        var ks = ['form','material','reg','latex'];
        for (var q = 0; q < ks.length; q++){ if (myA0.part[ks[q]] || pa.part[ks[q]]) return false; }
        // same format = same steps; a KNOWN material difference breaks it
        if (myA0.material && pa.material && myA0.material !== pa.material) return false;
        // a regulatory-status or latex difference also breaks a "straight swap"
        if ((myA0.reg || pa.reg) && myA0.reg !== pa.reg) return false;
        if ((myA0.latex || pa.latex) && myA0.latex !== pa.latex) return false;
        return true;
      }
      var vMine = numOf(pMine), vTheirs = numOf(pTheirs), vVol = numOf(pVol);
      var saveUnit = (vMine != null && vTheirs != null) ? (vTheirs - vMine) : null;
      var saveAnnual = (saveUnit != null && vVol != null) ? saveUnit * vVol : null;
      function gbp(n){ var neg = n < 0; n = Math.abs(n); var s = n >= 100 ? Math.round(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',') : n.toFixed(2); return (neg ? '−£' : '£') + s; }

      // THE DIFFERENCES — the specific, factual differences between these two
      // products, drawn from their own NHS Supply Chain catalogue descriptions.
      // This is the direct answer to "what's actually different, and how do I
      // use it" — a single head-to-head, not an auto-list of near-matches.
      var diffPts = [];
      if (myA0 && theirA0){
        if (theirA0.material && myA0.material && theirA0.material !== myA0.material){
          diffPts.push('<strong>Material:</strong> they are ' + esc(theirA0.material) + ', you are ' + esc(myA0.material) + '.'
            + (/porcine/.test(theirA0.material) && /plant/.test(myA0.material) ? ' <em>Why it matters:</em> porcine-origin products are declined by some patients on faith or personal grounds — a plant-derived alternative removes that conversation entirely.' : '')
            + (/biologic/.test(theirA0.material) && !/biologic/.test(myA0.material) ? ' <em>Why it matters:</em> biologic components bring preparation, storage and cost considerations a ready-to-use mechanical option avoids.' : '')
            + (/biologic/.test(myA0.material) && !/biologic/.test(theirA0.material) ? ' <em>Why it matters:</em> your active biologic mechanism is the premium argument — position on speed/reliability, not price.' : ''));
        }
        if (theirA0.form && myA0.form && theirA0.form !== myA0.form){
          diffPts.push('<strong>Format:</strong> their format is ' + esc(theirA0.form) + ', yours is ' + esc(myA0.form) + '.'
            + (/flowable/.test(theirA0.form) && /fabric|sponge|patch/.test(myA0.form) ? ' <em>Why it matters:</em> a flowable needs an applicator and prep at the table; a fabric is open-and-apply.' : ''));
        }
        var sRegM = shownAttr(myA0, 'reg'), sRegT = shownAttr(theirA0, 'reg');
        if ((myA0.reg || theirA0.reg) && sRegM !== sRegT){
          diffPts.push('<strong>Regulatory status:</strong> the catalogue lists yours as ' + esc(sRegM || 'unstated') + ' and theirs as ' + esc(sRegT || 'unstated') + '.'
            + (myA0.reg && /licensed/.test(myA0.reg) && theirA0.reg && /biocide/.test(theirA0.reg) ? ' <em>Why it matters:</em> for skin prep before invasive procedures, medicines and IPC policies generally require a licensed medicine with that indication — a biocide is for general skin disinfection. This is the difference that wins the meeting; verify both SmPCs/labels first.' : '')
            + (myA0.reg && /biocide/.test(myA0.reg) && theirA0.reg && /licensed/.test(theirA0.reg) ? ' <em>Why it matters:</em> expect the licensing question if the use is pre-procedure skin prep — prepare your regulatory answer before the meeting.' : ''));
        }
        var sLxM = shownAttr(myA0, 'latex'), sLxT = shownAttr(theirA0, 'latex');
        if ((myA0.latex || theirA0.latex) && sLxM !== sLxT){
          diffPts.push('<strong>Latex:</strong> yours is ' + esc(sLxM || 'unstated') + ', theirs is ' + esc(sLxT || 'unstated') + '.'
            + (myA0.latex === 'latex-free' && theirA0.latex === 'natural rubber latex' ? ' <em>Why it matters:</em> latex allergy (patients and staff) makes latex-free the default in many trust policies.' : ''));
        }
        if (myA0.silver === true && !shownAttr(theirA0, 'silver')) diffPts.push('<strong>Antimicrobial element:</strong> your entry carries a silver/antimicrobial element theirs does not mention — an infection-prevention angle (confirm against your IFU before quoting clinically).');
        if (theirA0.silver === true && !shownAttr(myA0, 'silver')) diffPts.push('<strong>Antimicrobial element:</strong> their entry carries a silver/antimicrobial element yours does not — be ready to answer the infection-prevention question.');
        if (myA0.bloodctl === true && !shownAttr(theirA0, 'bloodctl')) diffPts.push('<strong>Blood control:</strong> your entry specifies blood-control technology theirs does not mention — a sharps/exposure-safety angle (the 2013 Sharps Regulations make exposure reduction a legal duty).');
        if (theirA0.bloodctl === true && !shownAttr(myA0, 'bloodctl')) diffPts.push('<strong>Blood control:</strong> their entry specifies blood-control technology yours does not — know your answer on exposure safety.');
        if (myA0.needlefree === true && !shownAttr(theirA0, 'needlefree')) diffPts.push('<strong>Connector:</strong> your entry includes an integrated needle-free connector theirs does not mention — fewer parts to order and fewer connections to break.');
        if (myA0.tint === true && !shownAttr(theirA0, 'tint')) diffPts.push('<strong>Visibility:</strong> your range includes a tinted option and theirs does not mention one — clinicians can see exactly where skin has been prepped.');
        if (theirA0.tint === true && !shownAttr(myA0, 'tint')) diffPts.push('<strong>Visibility:</strong> their range includes a tinted option and yours does not mention one — be ready for the visible-coverage point.');
        if (theirA0.dehp === true && !shownAttr(myA0, 'dehp')) diffPts.push('<strong>DEHP:</strong> their entry notes DEHP and yours does not mention it' + (myA0.dehpfree === true ? ' — yours is catalogued as DEHP-free, which supports the safety and sustainability conversation.' : ' — if your product is DEHP-free, that supports the safety and sustainability conversation (verify before claiming).'));
        if (!diffPts.length && (myA0.material || myA0.form) && theirA0.packs !== myA0.packs) diffPts.push('Closest match in material and format — the differences are pack range (' + myA0.packs + ' vs ' + theirA0.packs + '), price and service, so your edge carries the argument.');
      }
      var diffHtml;
      if (diffPts.length){
        diffHtml = '<ul style="margin:2px 0 0;padding-left:18px;">' + diffPts.map(function(x){ return '<li style="margin:4px 0;">' + x + '</li>'; }).join('') + '</ul>'
          + '<div style="font-size:11.5px;color:#6f6b5e;margin-top:6px;">Derived from each product’s own NHS Supply Chain catalogue description. Class-level differences — always confirm specifics against the manufacturer’s IFU before quoting clinically.</div>';
      } else if (dMine && detailFor(theirs)){
        diffHtml = '<div style="font-size:13.5px;color:#39424d;">No catalogue-level material, format or regulatory difference found between these two — on paper this is a straight swap. Your differentiation is price, service, training and relationship (see below), not the product spec.</div>';
      } else {
        diffHtml = '<div style="font-size:13.5px;color:#39424d;">Live NHS Supply Chain description not held for one or both products, so a spec-level difference can’t be shown here. Use the AI prompt below for a deeper product-by-product comparison, or check each supplier’s own site.</div>';
      }
      h += '<div style="background:#fff;border:1px solid ' + LINE + ';border-left:3px solid ' + OX + ';border-radius:10px;padding:14px 16px;margin:12px 0;"><div style="font-size:15px;font-weight:800;">The differences — and how to differentiate</div><div style="font-size:13.5px;line-height:1.65;color:#39424d;margin-top:6px;">' + diffHtml + '</div></div>';


      // THE CASE FOR SWITCHING. A trust with a working incumbent needs a REASON to
      // change — find one in the data, take the rep's edge if given, and only then
      // use like-for-like as the closer (low-risk switch). Never lead with "it's
      // the same" — lead with what the trust gains.
      var reasons = [];
      function alertsFor(p){
        var sA = SUPOBJ[p.supplier]; if (!sA || !sA.alerts || !sA.alerts.length) return [];
        var keyw = (String(p.name).split(/[\s(]/)[0] || '').toLowerCase();
        return sA.alerts.filter(function(a){ return keyw && ((a.title || '') + ' ' + (a.detail || '')).toLowerCase().indexOf(keyw) !== -1; });
      }
      var theirAlerts = alertsFor(theirs);
      var mineAlerts = alertsFor(mine);
      if (edge) reasons.push('<strong>Your edge (lead with this):</strong> ' + esc(edge) + '. That is the reason for the meeting — everything below supports it.');
      if (saveAnnual != null && saveAnnual > 0){
        reasons.push('<strong>The number for procurement:</strong> at the prices you’ve entered, switching saves ' + gbp(saveUnit) + ' per unit — ' + gbp(saveAnnual) + ' a year at ' + vVol.toLocaleString('en-GB') + ' units. Full breakdown below; verify both prices on the catalogue before you quote it.');
      } else if (saveAnnual != null && saveAnnual < 0){
        reasons.push('<strong>Price honesty:</strong> at the prices you’ve entered, you are ' + gbp(-saveUnit) + ' more per unit (' + gbp(-saveAnnual) + ' a year). Price will not win this one — build the value case instead: value-based procurement caps whole-life cost at 40% of the score, and value (training, resilience, outcomes) carries 60%.');
      }
      if (theirAlerts.length){
        var a0 = theirAlerts[0];
        reasons.push('<strong>Live MHRA / safety action on their line:</strong> ' + esc(theirs.name) + ' — ' + esc(a0.title) + (a0.date ? ' (' + esc(a0.date) + ')' : '') + '. ' + esc(a0.detail || '') + (a0.use ? ' <em>' + esc(a0.use) + '</em>' : '') + (a0.url ? ' <a href="' + a0.url + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-size:11px;font-weight:600;">official alert &#8599;</a>' : '') + ' Quote the official alert verbatim — never embellish a safety issue.');
      }
      if (mineAlerts.length){
        reasons.push('<strong>Be upfront — your own line carries an active alert:</strong> ' + esc(mineAlerts[0].title) + '. Raise it before they do, with your remediation story ready; credibility is won here.');
      }
      var dTheirs = detailFor(theirs);
      if (dTheirs && dTheirs.items.some(function(it){ return it.status; })){
        reasons.push('<strong>Supply reliability:</strong> ' + esc(theirs.name) + ' (' + esc(theirs.supplier) + ') currently shows a suspended or updated pack on the live catalogue. If that is their incumbent, continuity of supply is your opening — a stockout is the one problem procurement cannot ignore.');
      }
      // "like-for-like" only when sameSteps(theirs) has confirmed an exact
      // classification + attribute match; otherwise this is a same-category
      // second source, not a like-for-like one.
      reasons.push('<strong>Second-source resilience:</strong> NHS value-based procurement scores supply-chain resilience, not just price. A ' + (sameSteps(theirs) ? 'like-for-like' : 'same-category') + ' second source de-risks a single-supplier category — you are not asking them to drop anyone, just to dual-source sensibly.');
      if (dMine && dTheirs && dMine.items.length > dTheirs.items.length){
        reasons.push('<strong>Range fit:</strong> you list ' + dMine.items.length + ' pack formats against ' + dTheirs.items.length + ' for ' + esc(theirs.name) + ' — match the format conversation to how their theatres actually order.');
      }
      if (kp(mine)) reasons.push('<strong>Product edge:</strong> ' + esc(kp(mine)) + '.');
      if (myA0 && theirA0 && myA0.material){
        if (/porcine|gelatin|collagen/.test(theirA0.material||'') && !/porcine|gelatin|collagen/.test(myA0.material)){ reasons.push('<strong>Material consideration:</strong> ' + esc(theirs.name) + ' is animal-derived (see differences above); yours is ' + esc(myA0.material) + ' — for some patients and faith groups that is a genuine clinical-choice reason.'); }
        if (/biologic/.test(theirA0.material||'') && !/biologic/.test(myA0.material)){ reasons.push('<strong>Prep, storage and cost class:</strong> ' + esc(theirs.name) + ' carries biologic components (prep/storage/cost implications); yours is ready off the shelf.'); }
        if (/biologic/.test(myA0.material)){ reasons.push('<strong>Performance positioning:</strong> your active biologic mechanism is the premium argument — position on speed and reliability, not price.'); }
      }
      if (myA0 && theirA0 && myA0.reg && /licensed/.test(myA0.reg) && theirA0.reg && /biocide/.test(theirA0.reg)){
        reasons.push('<strong>Regulatory status (your strongest card):</strong> the catalogue lists your product as a <em>medicinal product</em> while ' + esc(theirs.name) + ' is listed as a <em>biocide</em>. For skin prep before an invasive procedure, a licensed medicine with that indication is the defensible procurement choice — verify both products’ SmPC/labelling, then lead with the licence.');
      }
      if (myA0 && theirA0 && myA0.reg && /biocide/.test(myA0.reg) && theirA0.reg && /licensed/.test(theirA0.reg)){
        reasons.push('<strong>Be ready for the licence question:</strong> ' + esc(theirs.name) + ' is listed on the catalogue as a licensed <em>medicinal product</em> while yours is listed as a <em>biocide</em>. If the intended use is pre-procedure skin prep, expect medicines-policy scrutiny — know your regulatory position and intended-use wording before the meeting.');
      }
      if (myA0 && theirA0 && myA0.latex === 'latex-free' && theirA0.latex === 'natural rubber latex'){
        reasons.push('<strong>Latex-free:</strong> ' + esc(theirs.name) + ' is natural rubber latex on the catalogue listing; yours is latex-free — latex allergy affects patients <em>and</em> staff, and many trust policies now default to latex-free. A genuine clinical-choice reason.');
      }
      if (myA0 && myA0.silver === true && theirA0 && !shownAttr(theirA0, 'silver')){
        reasons.push('<strong>Antimicrobial element:</strong> your catalogue entry carries a silver/antimicrobial component ' + esc(theirs.name) + '’s entry does not mention — infection prevention is a scored, board-level priority. Confirm the claim wording against your IFU before quoting it clinically.');
      }
      reasons.push('<strong>Sustainability (not checked here):</strong> this comparison has not assessed either product’s sustainability — the catalogue doesn’t carry that data. Carbon and social value are scored at tender (Evergreen from Apr 2026), so if you think your product, packaging or logistics might carry a sustainability benefit for the trust, work it up in the Carbon Saving Calculator on this page.');
      reasons.push('<strong>Price check:</strong> framework prices are visible to catalogue account holders — compare unit and whole-life cost there before the meeting; if you win on price, that is the simplest case of all.');

      /* WHAT TO ASK — built from the differences actually found above, so the
         questions change with the pairing rather than being a stock list. Built
         HERE, after theirAlerts and dTheirs exist: both are `var`s declared
         further up this function, so calling it any earlier read them as
         undefined and silently dropped the alert-derived questions. */
      var askHtml = '<div style="background:#fff;border:1px solid ' + LINE + ';border-left:3px solid ' + GRN + ';border-radius:10px;padding:14px 16px;margin:12px 0;">'
        + '<div style="font-size:15px;font-weight:800;">What to ask them</div>'
        + '<div style="font-size:12.5px;color:#6b7684;margin-top:3px;line-height:1.55;">Knowing the difference is not the pitch &mdash; asking is. Each one says why it works, so you can adapt it in the room.</div>'
        + '<div style="font-size:13.5px;line-height:1.6;color:#39424d;margin-top:8px;">'
        + probingQuestions(mine, theirs, myA0, theirA0, theirAlerts,
            !!(dTheirs && dTheirs.items && dTheirs.items.some(function(it){ return it.status; })))
        + '</div></div>';

      var caseHtml = '<ul style="margin:2px 0 0;padding-left:18px;">' + reasons.map(function(x){ return '<li style="margin:3px 0;">' + x + '</li>'; }).join('') + '</ul>';

      // like-for-like as the CLOSER, never the opener
      if (sameSteps(theirs)){
        caseHtml += '<div style="margin-top:10px;padding:10px 14px;background:#edf5ee;border-left:3px solid ' + GRN + ';border-radius:0 8px 8px 0;font-size:13.5px;line-height:1.6;color:#39424d;"><strong>Then true like-for-like closes it.</strong> ' + esc(theirs.name) + ' is the same product type in the same format — the same steps to use, just from a different supplier. That means no retraining, no change to how theatres work, a simple side-by-side evaluation and a straight swap on the order template. Switching is a low-risk decision — that is the point to make, not “we’re the same”.</div>';
      } else {
        var sameForm2 = myA0 && theirA0 && myA0.form && theirA0.form && myA0.form === theirA0.form;
        if (sameForm2){
          caseHtml += '<div style="margin-top:10px;padding:10px 14px;background:#edf5ee;border-left:3px solid ' + GRN + ';border-radius:0 8px 8px 0;font-size:13.5px;line-height:1.6;color:#39424d;"><strong>Then make the evaluation easy.</strong> ' + esc(theirs.name) + ' is the same format, so the physical steps are familiar and the evaluation is light. It is still not a “straight swap” claim — the difference above is exactly what the evaluation should test and document. That honesty is your credibility.</div>';
        } else if (myA0 && theirA0){
          caseHtml += '<div style="margin-top:10px;padding:10px 14px;background:#edf5ee;border-left:3px solid ' + GRN + ';border-radius:0 8px 8px 0;font-size:13.5px;line-height:1.6;color:#39424d;"><strong>Then make the switch easy.</strong> ' + esc(theirs.name) + ' is a different format — the evaluation is still straightforward, but be upfront that the steps differ and plan familiarisation/training into your offer. Owning that honestly is more credible than glossing it.</div>';
        }
      }
      if (fwFor(mine)) caseHtml += '<div style="margin-top:8px;font-size:13px;color:#5a6470;"><strong>Buying route:</strong> you’re on ' + esc(fwFor(mine)) + ' — ordering is the easy part.</div>';
      else if (dMine) caseHtml += '<div style="margin-top:8px;font-size:13px;color:#5a6470;"><strong>Buying route:</strong> you’re live on the NHS Supply Chain catalogue (codes below) — ordering is the easy part.</div>';
      h += '<div style="background:#fff;border:1px solid ' + LINE + ';border-left:3px solid ' + GRN + ';border-radius:10px;padding:14px 16px;margin:12px 0;"><div style="font-size:15px;font-weight:800;">How to use it — the case for switching</div><div style="font-size:14px;line-height:1.65;color:#39424d;margin-top:6px;">' + caseHtml + '</div></div>';
      h += askHtml;

      if (saveAnnual != null){
        var srows = ''
          + '<tr><td style="padding:5px 8px;color:#5a6470;">Their price per unit</td><td style="padding:5px 8px;text-align:right;font-weight:700;">' + gbp(vTheirs) + '</td></tr>'
          + '<tr style="border-top:1px solid ' + LINE + ';"><td style="padding:5px 8px;color:#5a6470;">Your price per unit</td><td style="padding:5px 8px;text-align:right;font-weight:700;">' + gbp(vMine) + '</td></tr>'
          + '<tr style="border-top:1px solid ' + LINE + ';"><td style="padding:5px 8px;color:#5a6470;">Difference per unit</td><td style="padding:5px 8px;text-align:right;font-weight:700;">' + gbp(saveUnit) + '</td></tr>'
          + '<tr style="border-top:1px solid ' + LINE + ';"><td style="padding:5px 8px;color:#5a6470;">Units per year</td><td style="padding:5px 8px;text-align:right;font-weight:700;">' + vVol.toLocaleString('en-GB') + '</td></tr>'
          + '<tr style="border-top:2px solid ' + (saveAnnual > 0 ? GRN : OX) + ';"><td style="padding:6px 8px;font-weight:800;">' + (saveAnnual > 0 ? 'Annual saving to the trust' : 'Annual cost of choosing you on price alone') + '</td><td style="padding:6px 8px;text-align:right;font-weight:800;font-size:15px;color:' + (saveAnnual > 0 ? GRN : OX) + ';">' + gbp(Math.abs(saveAnnual)) + (vTheirs ? ' <span style="font-size:11.5px;color:#6b7684;font-weight:600;">(' + Math.abs(Math.round(saveUnit / vTheirs * 100)) + '% ' + (saveAnnual > 0 ? 'less' : 'more') + ')</span>' : '') + '</td></tr>';
        var snote = saveAnnual > 0
          ? 'Put this number next to the trust’s own published savings target (their annual report / board papers — the “Help me prepare” brief pulls it) and the conversation changes. Verify both prices on the live catalogue before you quote them.'
          : 'Do not lead on price. Lead on the value side value-based procurement actually scores — training, implementation support, resilience, outcomes (the five value domains carry a minimum 60% combined; whole-life cost should carry a maximum 40%) — and build the number in the Value Case Calculator. Verify both prices on the live catalogue first.';
        h += '<div style="background:#fff;border:1px solid ' + LINE + ';border-left:3px solid ' + (saveAnnual > 0 ? GRN : OX) + ';border-radius:10px;padding:14px 16px;margin:12px 0;"><div style="font-size:15px;font-weight:800;">The savings calculation — your numbers, worked through</div><div style="font-size:12px;color:#6b7684;margin:2px 0 8px;">Based on the prices you entered against ' + esc(theirs.name) + '. Framework prices move — always confirm on the catalogue (customer login) before quoting.</div><table style="border-collapse:collapse;min-width:300px;max-width:440px;width:100%;font-size:13px;">' + srows + '</table><div style="font-size:13px;line-height:1.6;color:#39424d;margin-top:8px;">' + snote + '</div></div>';
      }

      // WHY TRUSTS ACTUALLY SWITCH — the evidenced drivers (researched & sourced),
      // auto-mapped: which does THIS case activate? Ticked = live in your case now.
      var DRIVERS = [
        {n:'Cost pressure / CIP savings', ev:'Product switches are a standard cost-improvement lever (Carter set a £700m procurement savings target; system needs £11bn in 2025/26).', src:'https://www.gov.uk/government/news/review-shows-how-nhs-hospitals-can-save-money-and-improve-care',
          on: /sav|price|cost|%|cheap/i.test(edge||'') || (saveAnnual != null && saveAnnual > 0), note: (saveAnnual != null && saveAnnual > 0) ? ('your saving is quantified below (' + gbp(saveAnnual) + '/year) — set it against their CIP target') : 'your edge is a saving — quantify it against their CIP target'},
        {n:'Contract / framework renewal cycle', ev:'Frameworks run 2–4 years and new suppliers join at re-tender — the natural switch window.', src:'https://www.supplychain.nhs.uk/suppliers/contract-and-tender-process/',
          on: /award|202[6-8]/.test(mine.fwDates||''), note: mine.fwDates ? ('your framework timing: ' + mine.fwDates) : 'check the category’s renewal date in the Procurement Calendar'},
        {n:'Value-based procurement scoring', ev:'DHSC national standard: five value domains carry a minimum 60% combined weighting, of which social value is at least 10%; whole-life cost should carry a maximum weighting of 40%. A framework provider that deviates must present its rationale. Better-value challengers can beat cheaper incumbents.', src:'https://www.gov.uk/government/publications/value-based-procurement-for-medical-technology',
          on: true, note:'build the number in the Value Case Calculator — this is the scoring system your case is judged in'},
        {n:'Supply disruption / discontinuation', ev:'When an incumbent discontinued high-usage suture lines, South Yorkshire ICS switched to a framework alternative, saved £553,000, and two more trusts followed — a rival’s supply problem (discontinuation, suspension or recall) is a proven switch trigger.', src:'https://www.supplychain.nhs.uk/news-article/suture-switch-collaboration/',
          on: !!(dTheirs && dTheirs.items.some(function(it){ return it.status; })), note:'their line shows a suspended/updated pack — lead with continuity of supply'},
        {n:'Supply-chain resilience / dual sourcing', ev:'Resilience is one of the five scored VBP value domains — a second source in the same category de-risks single-supplier reliance.', src:'https://www.nhsconfed.org/publications/supply-chain-resilience',
          on: true, note:'position as sensible dual-sourcing, not a rip-and-replace'},
        {n:'Standardisation / rationalising variation', ev:'Carter found 30,000 suppliers, 20,000 brands and 400,000+ product codes across 22 trusts — consolidation is policy.', src:'https://www.gov.uk/government/news/review-shows-how-nhs-hospitals-can-save-money-and-improve-care',
          on: allComps.length >= 5, note:'a fragmented category — offer to simplify their range'},
        {n:'Clinical evaluation & clinician acceptance', ev:'Switches stick when clinicians co-own the evaluation; resistance breeds workarounds (published NHS evidence).', src:'https://pmc.ncbi.nlm.nih.gov/articles/PMC8512597/',
          on: sameSteps(theirs), note:'true like-for-like = a light evaluation — design it WITH their clinical lead'},
        {n:'Training & implementation support (scored)', ev:'Ease of use, training and implementation support are explicitly scored inside the VBP value domains, which carry a minimum 60% combined weighting.', src:'https://www.gov.uk/government/publications/value-based-procurement-for-medical-technology',
          on: (sameSteps(theirs) || /train|support|implement|educat/i.test(edge||'')), note:'same-steps switch or a training offer — either scores here'},
        {n:'Safety alerts & regulation', ev:'MHRA alerts and regulation force substitutions (e.g. the 2013 Sharps Regulations drove NHS-wide device switches).', src: (theirAlerts.length && theirAlerts[0].url) ? theirAlerts[0].url : 'https://www.hse.gov.uk/pubns/hsis7.htm',
          on: theirAlerts.length > 0, note: theirAlerts.length ? ('a live MHRA action touches ' + theirs.name + ' — this is your strongest driver right now') : 'watch the Live Desk — if an alert touches the incumbent, this becomes your strongest driver overnight'},
        {n:'Sustainability / net zero', ev:'10% minimum social value weighting now; full scope 1–3 Carbon Reduction Plans required from April 2027.', src:'https://www.england.nhs.uk/long-read/2027-nhs-carbon-reduction-plan-requirements/',
          on: /carbon|sustain|green|packag/i.test(edge||''), note:'if you hold a carbon/packaging advantage, it is scored — quantify it in the Carbon Saving Calculator'},
        {n:'Relationships & trust', ev:'Established supplier contacts cement incumbents (published NHS evidence) — which is why the relationship IS the strategy.', src:'https://pmc.ncbi.nlm.nih.gov/articles/PMC8512597/',
          on: true, note:'people buy from people — your presence, service and follow-through are a scored and felt differentiator'},
        {n:'GIRFT data exposure', ev:'GIRFT’s specialty reports flag procurement variation and directly prompt trusts to review products.', src:'https://gettingitrightfirsttime.co.uk/',
          on: /theatre|surg/i.test((mine.specs||[]).join(' ')) || mine.type === 'haemostat', note:'a surgical category — GIRFT variation data supports the standardisation conversation'}
      ];
      var dOn = DRIVERS.filter(function(d){ return d.on; });
      var dOff = DRIVERS.filter(function(d){ return !d.on; });
      function drow(d, on){
        return '<li style="margin:4px 0;' + (on ? '' : 'opacity:.55;') + '"><strong>' + (on ? '✓ ' : '· ') + esc(d.n) + '</strong> — ' + d.ev + (on && d.note ? ' <span style="color:#14432f;font-weight:600;">Your case: ' + d.note + '.</span>' : (d.note ? ' <span style="color:#6f6b5e;">' + d.note + '.</span>' : '')) + ' <a href="' + d.src + '" target="_blank" rel="noopener" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-size:11px;font-weight:600;">source &#8599;</a></li>';
      }
      h += '<div style="background:#fff;border:1px solid ' + LINE + ';border-left:3px solid ' + GOLD + ';border-radius:10px;padding:14px 16px;margin:12px 0;"><div style="font-size:15px;font-weight:800;">Why trusts actually switch — and where your case lands</div><div style="font-size:12px;color:#6b7684;margin:2px 0 6px;">The evidenced switch drivers from published NHS sources. ✓ = active in your case now (' + dOn.length + ' of ' + DRIVERS.length + ').</div><ul style="margin:2px 0 0;padding-left:18px;font-size:13px;line-height:1.6;color:#39424d;">' + dOn.map(function(d){ return drow(d, true); }).join('') + dOff.map(function(d){ return drow(d, false); }).join('') + '</ul></div>';

      // SIDE BY SIDE — just the two products, so the rep looks with their own eyes;
      // followed by coaching prompts the tool cannot answer for them.
      var sbs = [mine, theirs].map(function(p){
        var d3 = detailFor(p); if (!d3 || !d3.items) return null;
        var seenU = {}, imgs = [];
        d3.items.filter(function(x){ return !x.status; }).concat(d3.items.filter(function(x){ return x.status; })).forEach(function(x){
          if (x.img && !seenU[x.img]){ seenU[x.img] = 1; imgs.push(x.img); }
        });
        imgs.sort(function(a, b){ return (/group/i.test(b) ? 1 : 0) - (/group/i.test(a) ? 1 : 0); });
        return imgs.length ? { p: p, imgs: imgs.slice(0, 3) } : null;
      }).filter(Boolean);
      if (sbs.length >= 2){
        var cells = sbs.map(function(x){
          var isMine = x.p === mine;
          var ih = x.imgs.length > 1 ? 110 : 150;
          var imrow = '<div style="display:flex;gap:6px;">' + x.imgs.map(function(u){
            return '<a href="' + esc(u) + '" target="_blank" rel="noopener" style="flex:1;min-width:0;"><img src="' + esc(u) + '" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.parentNode.style.display=\'none\'" style="width:100%;height:' + ih + 'px;object-fit:contain;background:#fff;border:1px solid #f0ede5;border-radius:6px;"></a>';
          }).join('') + '</div>';
          return '<div style="flex:1 1 240px;max-width:340px;text-align:center;padding:10px;border:2px solid ' + (isMine ? GRN : LINE) + ';border-radius:10px;background:#fff;">' + imrow
            + '<div style="font-weight:800;font-size:13px;margin-top:6px;">' + esc(x.p.name) + (isMine ? ' <span style="color:' + GRN + ';font-size:11px;">(you)</span>' : '') + '</div>'
            + '<div style="font-size:11.5px;color:#6b7684;">' + esc(x.p.supplier) + '</div>'
            + '<div style="font-size:10.5px;color:#6f6b5e;margin-top:2px;">click a photo for full size</div></div>';
        }).join('');
        h += '<div style="background:#fff;border:1px solid ' + LINE + ';border-left:3px solid ' + GRN + ';border-radius:10px;padding:14px 16px;margin:12px 0;">'
          + '<div style="font-size:15px;font-weight:800;">Look at them side by side — then think like the customer</div>'
          + '<div style="font-size:12.5px;color:#6b7684;margin:2px 0 10px;">Live photographs from the NHS Supply Chain catalogue, exactly as each supplier uploaded them; sometimes the product itself, sometimes in its packaging. The data above tells you what is listed; your own eyes and product knowledge find the rest.</div>'
          + '<div style="display:flex;flex-wrap:wrap;gap:12px;justify-content:flex-start;">' + cells + '</div>'
          + '<div style="margin-top:12px;padding:10px 14px;background:#fbf7ec;border-left:3px solid ' + GOLD + ';border-radius:0 8px 8px 0;font-size:13.5px;line-height:1.65;color:#39424d;"><strong>Now add what only you know:</strong>'
          + '<ul style="margin:4px 0 0;padding-left:18px;">'
          + '<li style="margin:3px 0;">What other differences are you aware of from handling or demonstrating these products — application, feel, packaging, waste, shelf life?</li>'
          + '<li style="margin:3px 0;">What else could make this customer interested — delivery times, UK stockholding, price, sustainability, pack sizes that match how they order?</li>'
          + '<li style="margin:3px 0;">What comes with your product beyond the product itself — training, clinical support, implementation help, audit support? Training and implementation support are explicitly scored in NHS value-based procurement, so say so.</li>'
          + '</ul></div></div>';
      }

      // On-page product detail (image + every pack code) for both products
      var withDetail = [mine, theirs].filter(function(p){ return detailFor(p); });
      if (withDetail.length){
        var cards = withDetail.map(function(p){ return detailCard(p, p === mine); }).join('');
        h += '<div style="margin:14px 0 4px;font-size:15px;font-weight:800;">Product detail — live from NHS Supply Chain</div>';
        h += '<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px;">' + cards + '</div>';
        h += '<div style="font-size:11.5px;color:#6f6b5e;margin-top:6px;">Images, descriptions, pack sizes and NPC / MPC codes are drawn from the public NHS Supply Chain catalogue. Prices need a customer login.</div>';
      }

      // Other tracked products in the same category — a quick way to switch who
      // you're compared against without retyping, kept secondary to the main
      // head-to-head above (the rep asked for ONE clear comparison, not a list).
      var others = (chosenSupTheirs ? competitorsOf(mine, chosenSupTheirs) : allComps).filter(function(p){ return p !== theirs; });
      if (others.length){
        h += '<div style="margin:14px 0 0;font-size:12.5px;color:#5f6b78;max-height:260px;overflow-y:auto;">All ' + others.length + ' other tracked match' + (others.length === 1 ? '' : 'es') + (chosenSupTheirs ? ' from ' + esc(chosenSupTheirs) : '') + ': ' + others.map(function(p){ return '<a href="#" class="msh-cmp-other" data-name="' + esc(p.name) + '" data-supplier="' + esc(p.supplier) + '" style="color:#14304F;text-decoration:underline;text-underline-offset:2px;font-weight:600;">' + esc(p.name) + ' (' + esc(p.supplier) + ')</a>'; }).join(', ') + ' — click one to compare against that instead.</div>';
      }

      // optional angle
      var body;
      if (angle === 'Objection handling (MSTP)') body = objection(mine, theirs);
      else body = (angle && ANGLE[angle] ? ANGLE[angle] : 'Optional — pick “what matters most” above for a tailored play, including Objection handling (MSTP): Acknowledge &rarr; Reframe &rarr; One more question.') + ' ' + link('Open the Value Case Calculator', 1109) + '.';
      h += '<div style="background:#fff;border:1px solid ' + LINE + ';border-left:3px solid ' + GOLD + ';border-radius:10px;padding:14px 16px;margin:12px 0;"><div style="font-size:15px;font-weight:800;">How you could use this' + (angle ? ' — ' + esc(angle) : ' (optional)') + '</div><div style="font-size:14px;line-height:1.65;color:#39424d;margin-top:4px;">' + body + '</div></div>';

      // Prompt questions to dig deeper — replaced the "copy into your AI assistant"
      // prompt on 17/08/2026: an external AI tool asked to fill in what this page
      // doesn't hold will readily invent clinical/commercial detail about somebody
      // else's product, on a page that is otherwise sourced line-by-line. These
      // questions point the rep back at what IS verified — the detail above and
      // their own product knowledge — rather than out to an unverified source.
      var qPrompts = [
        'What is actually different between ' + esc(mine.name) + ' and ' + esc(theirs.name) + ', beyond what is shown above?',
        'Which of those differences would this particular buyer care about most?',
        'What do I know from handling or demonstrating either product that the catalogue and website don’t show?'
      ];
      h += '<div style="background:' + SOFT + ';border:1px dashed ' + GOLD + ';border-radius:10px;padding:12px 16px;margin:12px 0;"><div style="font-size:13px;font-weight:700;color:' + INK + ';">Before the meeting — questions to work through yourself:</div><ul style="margin:6px 0 0;padding-left:18px;font-size:13px;line-height:1.7;color:#39424d;">' + qPrompts.map(function(q){ return '<li>' + q + '</li>'; }).join('') + '</ul></div>';

      // Hand-off into "Help me prepare" — carries this product & supplier across.
      h += '<div style="margin:14px 0 6px;"><a href="#msh-meeting-prep" id="msh-handoff" data-supplier="' + esc(mine.supplier) + '" data-product="' + esc(mine.name) + '" style="display:inline-block;background:' + GRN + ';color:#fff;border-radius:8px;padding:11px 20px;font-weight:700;font-size:14px;text-decoration:none;">Take this into &ldquo;Help me prepare&rdquo; &rarr;</a><span style="font-size:12px;color:#6f6b5e;margin-left:10px;">carries this product into your meeting brief</span></div>';
      h += '<div style="font-size:12px;color:#6f6b5e;">This comparison uses only what is published on the NHS Supply Chain catalogue and on each supplier’s own website — nothing else and nothing invented. Product names are the suppliers’ own; framework is top-level (verify the lot at source); NPC / MPC codes and images are from the public NHS Supply Chain catalogue (prices need login). An empty or “not stated” field means the source is silent, not that the product lacks it.</div>';
      return h;
    }

    function addCopy(container){
      if (!container.textContent || container.textContent.indexOf('Type your product') !== -1) return;
      var b = el('button', 'background:#a8842c !important;color:#ffffff !important;border:0;border-radius:8px;padding:9px 16px;font-weight:800;font-size:13.5px;cursor:pointer;margin:4px 0 10px;box-shadow:0 1px 3px rgba(0,0,0,.12);', 'Copy brief');
      b.addEventListener('click', function(){ var t = container.innerText.replace('Copy brief','').trim(); if (navigator.clipboard) { navigator.clipboard.writeText(t); b.textContent='Copied ✓'; setTimeout(function(){ b.textContent='Copy brief'; }, 1500); } });
      container.insertBefore(b, container.firstChild);
    }
  }
})();
