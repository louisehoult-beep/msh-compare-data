// The Hub tab (plan step D, Live Desk 1.2.0). The pages stay on WordPress; the
// native HubView plugin (android HubWebActivity, ios HubView.swift) shows them in
// a web view with its own persistent cookies and the MSHLiveDeskApp/<platform>
// user-agent token, which switches on the Hub's in-app mode. Nothing here links
// to Join, Register, pricing or checkout (App Store 3.1.1).

export const HUB_ORIGIN = 'https://medsalesintelligencehub.co.uk';
const BASE = '/medical-sales-hub/';
export const LOGIN_PATH = '/login/';

// Every entry is a member page (plan "Works as is" / "Works with changes").
export const HUB_MENU = [
  { key: 'myhub', label: 'My Hub', icon: 'user', path: BASE + 'my-hub/' },
  { key: 'desks', label: 'Speciality desks', icon: 'desk', group: 'desks' },
  { key: 'calendar', label: 'Calendar', icon: 'cal', path: BASE + 'calendar/' },
  { key: 'ask', label: 'Ask the Hub', icon: 'ask', path: BASE + 'ask/' },
  { key: 'downloads', label: 'Downloads', icon: 'down', path: BASE + 'downloads/' },
  { key: 'listen', label: 'Podcasts and The Radar', icon: 'mic', group: 'listen' },
  { key: 'shiftkit', label: 'Shift Kit', icon: 'kit', group: 'shiftkit' },
  { key: 'tools', label: 'Tools', icon: 'tool', path: BASE + 'med-sales-tools/' },
];

export const HUB_GROUPS = {
  listen: [
    { key: 'podcasts', label: 'Podcasts', path: BASE + 'podcasts/' },
    { key: 'radar', label: 'The Radar', path: BASE + 'the-radar/' },
  ],
  shiftkit: [
    { key: 'sbar', label: 'SBAR handover builder', path: BASE + 'shift-kit-sbar/' },
    { key: 'ivrates', label: 'IV rate calculator', path: BASE + 'shift-kit-iv-rates/' },
    { key: 'news2', label: 'NEWS2 reference and escalation', path: BASE + 'shift-kit-news2/' },
    { key: 'restore2', label: 'RESTORE2 in care homes', path: BASE + 'shift-kit-restore2/' },
  ],
};

// Speciality desks: the member's chosen specialities first (in the order they
// were picked), then every other desk A to Z.
export function deskList(specialities, chosen = []) {
  const list = specialities || [];
  const picked = chosen || [];
  const bySlug = new Map(list.map((s) => [s.slug, s]));
  const mine = picked.filter((slug) => bySlug.has(slug)).map((slug) => ({ ...bySlug.get(slug), mine: true }));
  const rest = list.filter((s) => !picked.includes(s.slug)).map((s) => ({ ...s, mine: false }))
    .sort((a, b) => a.label.localeCompare(b.label));
  return [...mine, ...rest].map((s) => ({ key: 'desk:' + s.slug, label: s.label, mine: s.mine, path: BASE + s.slug + '/' }));
}

export const hubUrl = (path) => HUB_ORIGIN + (path || LOGIN_PATH);

// Which page a menu key opens (desks are "desk:<slug>"); null for anything unknown.
export function pathFor(key, specialities) {
  if (key === 'login') return LOGIN_PATH;
  if (key.startsWith('desk:')) {
    const slug = key.slice(5);
    return (specialities || []).some((s) => s.slug === slug) ? BASE + slug + '/' : null;
  }
  const top = HUB_MENU.find((m) => m.key === key && m.path);
  if (top) return top.path;
  for (const g of Object.values(HUB_GROUPS)) {
    const hit = g.find((m) => m.key === key);
    if (hit) return hit.path;
  }
  return null;
}

// The link rules the native views apply. HubWebActivity.java and HubView.swift
// implement the same table; this copy is the tested statement of it.
//   stay      Hub pages and elevateandthrive.uk/sso-bridge* (the Hub login bridge)
//   outside   any other site, and every target=_blank / window.open
//   share     PDFs -> the share sheet
//   calendar  .ics -> Add to calendar
//   app       mailto: and tel: -> the mail or phone app
const HUB_HOSTS = ['medsalesintelligencehub.co.uk', 'www.medsalesintelligencehub.co.uk'];
const BRIDGE_HOSTS = ['elevateandthrive.uk', 'www.elevateandthrive.uk'];
export function linkAction(href, { newWindow = false, mime = '' } = {}) {
  let u;
  try { u = new URL(href); } catch { return 'ignore'; }
  const scheme = u.protocol.replace(':', '').toLowerCase();
  if (scheme === 'mailto' || scheme === 'tel') return 'app';
  if (scheme === 'blob' || scheme === 'data') return /calendar/i.test(mime) ? 'calendar' : /pdf/i.test(mime) ? 'share' : 'file';
  if (scheme === 'about') return 'stay';
  if (scheme !== 'https' && scheme !== 'http') return 'outside';
  const path = u.pathname.toLowerCase();
  if (/calendar/i.test(mime) || path.endsWith('.ics')) return 'calendar';
  if (/pdf/i.test(mime) || path.endsWith('.pdf')) return 'share';
  if (newWindow) return 'outside';
  const host = u.hostname.toLowerCase();
  if (HUB_HOSTS.includes(host)) return 'stay';
  if (scheme === 'https' && BRIDGE_HOSTS.includes(host) && u.pathname.startsWith('/sso-bridge')) return 'stay';
  return 'outside';
}

// Never shown in the app (plan "Hidden in the app"): buying and account pages.
const SELLING = /\/(join-the-hub|register|checkout|cart|shop|subscribe|pricing|membership-options|affiliate)/i;
export const isSellingPath = (path) => SELLING.test(path || '');
