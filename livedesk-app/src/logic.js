// Pure helpers for the Live Desk app: no DOM, no plugins, so node --test runs them.

export const LINK_SCHEME = 'uk.co.medsalesintelligencehub.livedesk://';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "2026-10-01" -> "1 Oct". Anything unreadable -> "". */
export function shortDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '');
  if (!m) return '';
  const mon = MONTHS[Number(m[2]) - 1];
  return mon ? `${Number(m[3])} ${mon}` : '';
}

/** "2026-10-01T09:35:00Z" -> "1 Oct, 10:35" in UK time. */
export function stamp(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/London', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false,
  }).formatToParts(d);
  const get = (t) => (parts.find((p) => p.type === t) || {}).value || '';
  return `${get('day')} ${get('month')}, ${get('hour')}:${get('minute')}`;
}

/** The member pass from a link back from the Hub page, or null. */
export function passFromLink(url) {
  if (typeof url !== 'string' || !url.startsWith(LINK_SCHEME + 'link')) return null;
  const q = url.indexOf('?');
  if (q < 0) return null;
  const pass = new URLSearchParams(url.slice(q + 1)).get('pass');
  return pass && /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(pass) ? pass : null;
}

/** Feed panels narrowed to the chosen specialities. Empty choice = everything.
 *  Note rows (panel status lines) are kept only when nothing is filtered.
 *  Panels left with no rows are dropped. */
export function filterFeed(feed, chosen) {
  const panels = (feed && feed.panels) || [];
  if (!chosen || !chosen.length) return panels;
  const want = new Set(chosen);
  return panels
    .map((p) => ({ ...p, rows: (p.rows || []).filter((r) => r.kind !== 'note' && (r.specialities || []).some((s) => want.has(s))) }))
    .filter((p) => p.rows.length);
}

/** Count of rows marked new across the panels. */
export function newCount(panels) {
  return panels.reduce((n, p) => n + (p.rows || []).filter((r) => r.new).length, 0);
}

/** Only http(s) links are opened. */
export function safeUrl(u) {
  return typeof u === 'string' && /^https?:\/\//i.test(u) ? u : '';
}

/** Alert items carried in a notification's data, or []. */
export function itemsFromNotification(data) {
  if (!data || typeof data.items !== 'string') return [];
  try {
    const items = JSON.parse(data.items);
    return Array.isArray(items) ? items.filter((i) => i && typeof i.t === 'string') : [];
  } catch {
    return [];
  }
}

/** Look for a desk panel, from its key or title: colour token, photo band, icon name.
 *  Mirrors the colour per desk on the Hub's Live Desk page. */
const THEMES = [
  [/MHRA|ALERT|RECALL|SAFETY|FIELD/, { c: 'alert', img: 'policy', icon: 'shield' }],
  [/SUPPLY|AVAILAB|SHORTAGE|DISCONTINU/, { c: 'supply', img: 'generic', icon: 'box' }],
  [/NICE|GUIDANCE|GUIDELINE/, { c: 'nice', img: 'respiratory', icon: 'doc' }],
  [/TENDER|PROCURE|FRAMEWORK|AWARD|CONTRACT/, { c: 'tender', img: 'procurement', icon: 'bars' }],
  [/NHS|DHSC|POLICY|ICB|GOVERN/, { c: 'nhs', img: 'policy', icon: 'pillar' }],
  [/INDUSTRY|WIRE|NEWS|DIGITAL|TECH/, { c: 'wire', img: 'digital', icon: 'globe' }],
];
export function deskTheme(panel) {
  const k = String(((panel && (panel.key || '')) + ' ' + ((panel && panel.title) || ''))).toUpperCase();
  for (const [re, t] of THEMES) if (re.test(k)) return t;
  return { c: 'other', img: 'generic', icon: 'pulse' };
}

/** Stories for the swipe cards at the top of the Desk: lead rows first, then new
 *  rows, then each desk's first row, one list with no repeats, at most max.
 *  Each comes back with the panel it sits in. */
export function topStories(panels, max = 8) {
  const out = []; const seen = new Set();
  const add = (p, r) => {
    const k = r.url + '|' + r.title;
    if (seen.has(k) || out.length >= max) return;
    seen.add(k); out.push({ panel: p, row: r });
  };
  const rowsOf = (p) => (p.rows || []).filter((r) => r.kind !== 'note');
  panels.forEach((p) => rowsOf(p).filter((r) => r.lead).forEach((r) => add(p, r)));
  panels.forEach((p) => rowsOf(p).filter((r) => r.new).forEach((r) => add(p, r)));
  panels.forEach((p) => { const r = rowsOf(p)[0]; if (r) add(p, r); });
  return out;
}

/** Careers roles for a choice of areas and specialities. Empty choice = everything.
 *  A role with no stated area, or no mapped speciality, is never hidden by a choice
 *  it cannot answer (mirrors matches() in scripts/careers_feed.py). */
export function filterCareers(careers, regions, specs) {
  const roles = (careers && careers.roles) || [];
  return roles.filter((r) => {
    if (regions && regions.length && (r.regions || []).length && !r.regions.some((x) => regions.includes(x))) return false;
    if (specs && specs.length && (r.specialities || []).length && !r.specialities.some((x) => specs.includes(x))) return false;
    return true;
  });
}

/** Keep the feed's order, but put roles that name one of the chosen areas before
 *  roles with no stated area. */
export function rankCareers(roles, regions) {
  if (!regions || !regions.length) return roles;
  const named = (r) => (r.regions || []).some((x) => regions.includes(x));
  return [...roles.filter(named), ...roles.filter((r) => !named(r))];
}

// What to show when password sign-in fails. Everything used to read "did not match",
// which hid an unconfirmed reviewer account behind what looked like a wrong password
// through two store rejections (04/11/2026). Only wrong credentials say that now.
export function passwordErrorNote(error) {
  const code = String(error?.code || '');
  const msg = String(error?.message || '').toLowerCase();
  if (code === 'email_not_confirmed' || msg.includes('not confirmed')) return 'This account has not been confirmed yet. Use the email code instead, or contact support.';
  if (code === 'over_request_rate_limit' || error?.status === 429) return 'Too many attempts. Wait a few minutes and try again.';
  if (code === 'invalid_credentials' || msg.includes('invalid login')) return 'That email and password did not match.';
  return 'Could not sign in just now. Check your connection and try again.';
}

// Hub membership sold in the app (plan step D2). Plans come from the RevenueCat
// offering "hub"; prices are the store's own (App Store 3.1.2). Empty until the
// store products exist, so the app shows nothing about it before then.
export const HUB_OFFERING = 'hub';
export const HUB_ENTITLEMENT = 'hub';
const PERIODS = { MONTHLY: 'month', ANNUAL: 'year' };
export function hubPlans(offerings) {
  const o = offerings && offerings.all && offerings.all[HUB_OFFERING];
  return ((o && o.availablePackages) || [])
    .filter((p) => PERIODS[p.packageType])
    .map((p) => ({ id: p.identifier, title: PERIODS[p.packageType] === 'year' ? 'Hub annual' : 'Hub monthly',
      price: (p.product && p.product.priceString) || '', period: PERIODS[p.packageType] }))
    .sort((a, b) => (a.period === 'year') - (b.period === 'year'));
}
export function hasHub(customerInfo) {
  const a = customerInfo && customerInfo.entitlements && customerInfo.entitlements.active;
  return !!(a && a[HUB_ENTITLEMENT]);
}
// A Hub membership is tied to a confirmed email, so a guest must sign in first.
export function canBuyHub(user) {
  return !!(user && !user.is_anonymous && user.email && (user.email_confirmed_at || user.confirmed_at));
}

// ---------------------------------------------------------------- 1.2.1 additions
// The feed is rewritten every hour. Older than this and the Desk says so plainly
// instead of showing the green "Updated" pill (an old feed looked live).
export const STALE_HOURS = 3;
export function isStale(asOf, now = Date.now(), hours = STALE_HOURS) {
  const t = new Date(asOf).getTime();
  if (Number.isNaN(t)) return false;
  return now - t > hours * 3600 * 1000;
}

const norm = (s) => String(s || '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '');
/** Every word of the query must appear somewhere in the text. Empty query matches. */
export function matchesQuery(text, q) {
  const words = norm(q).split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = norm(text);
  return words.every((w) => hay.includes(w));
}
const rowText = (r) => [r.title, r.summary, r.badge, r.source, r.use, ...((r.members || []).map((m) => m.title))].join(' ');

/** Panels narrowed to rows matching a search, and/or to rows marked new.
 *  Note rows go whenever either narrowing is on; panels left empty are dropped. */
export function narrowFeed(panels, { q = '', onlyNew = false } = {}) {
  if (!String(q).trim() && !onlyNew) return panels;
  return (panels || [])
    .map((p) => ({ ...p, rows: (p.rows || []).filter((r) => r.kind !== 'note' && (!onlyNew || r.new) && matchesQuery(rowText(r) + ' ' + (p.title || ''), q)) }))
    .filter((p) => p.rows.length);
}

/** Careers roles matching a search over title, company, location and kind. */
export function searchCareers(roles, q) {
  return (roles || []).filter((r) => matchesQuery([r.title, r.company, r.location, r.kind].join(' '), q));
}

// Saved items: kept on the phone only (Preferences), so they work offline and
// nothing new is stored on the server. Keyed by link, else title.
export const SAVED_MAX = 200;
export const savedKey = (row) => String((row && (row.url || row.title)) || '');
export function isSaved(saved, row) {
  const k = savedKey(row);
  return !!k && (saved || []).some((s) => savedKey(s) === k);
}
/** Saved list with this row added (newest first) or, if already there, removed. */
export function toggleSaved(saved, row, desk = '', now = Date.now()) {
  const list = Array.isArray(saved) ? saved : [];
  const k = savedKey(row);
  if (!k) return list;
  if (list.some((s) => savedKey(s) === k)) return list.filter((s) => savedKey(s) !== k);
  const item = { title: String(row.title || ''), url: String(row.url || ''), date: row.date || null, desk: String(desk || ''), savedAt: now };
  if (row.badge) item.badge = String(row.badge);
  if (row.summary) item.summary = String(row.summary);
  return [item, ...list].slice(0, SAVED_MAX);
}
