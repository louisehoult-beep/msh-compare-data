// Live Desk app. One screen at a time, rendered into #app.
//
//   first launch -> guest account (no details asked) -> (no access) access
//   screen: connect Hub membership, subscribe, or sign in to an existing
//   account -> (access) Desk | Alerts | Account
//
// App Store 5.1.1(v) (rejection 19/11/2026): registering must not be required
// to buy. A guest is an anonymous Supabase user: it holds the subscription
// with no email. Signing in is optional; Restore purchases moves a
// subscription to whichever account is signed in (webhook TRANSFER).
//
// Server: the Supabase Edge Function "livedesk" (supabase/functions/livedesk).
// Hub members connect by opening the Hub's "Live Desk app" page, which hands a
// member pass back through LINK_SCHEME (docs/hub-page-livedesk-app-link.html).
// Store rules (App Store 3.1.1 and 3.1.3(b), UK storefront): the app never
// links to, names or prices any way to buy outside the app. A Hub member just
// connects; everyone else subscribes in the app.

import { createClient } from '@supabase/supabase-js';
import { App } from '@capacitor/app';
import { Browser } from '@capacitor/browser';
import { Capacitor } from '@capacitor/core';
import { Preferences } from '@capacitor/preferences';
import { SplashScreen } from '@capacitor/splash-screen';
import { StatusBar, Style } from '@capacitor/status-bar';
import { FirebaseMessaging } from '@capacitor-firebase/messaging';
import { Purchases } from '@revenuecat/purchases-capacitor';
import { CONFIG } from './config.js';
import { HubView, HUB_MENU, HUB_GROUPS, deskList, pathFor, hubUrl } from './hub.js';
import {
  deskTheme, filterFeed, itemsFromNotification, topStories, newCount, passFromLink, safeUrl, shortDate, stamp, filterCareers, rankCareers, passwordErrorNote,
  hubPlans, hasHub, canBuyHub, HUB_OFFERING, isStale, narrowFeed, searchCareers, toggleSaved, isSaved, savedKey } from './logic.js';

const NATIVE = Capacitor.isNativePlatform();
const PLATFORM = Capacitor.getPlatform(); // 'ios' | 'android' | 'web'
const $app = document.getElementById('app');

// ---------------------------------------------------------------- storage
const store = {
  async get(k) { return (await Preferences.get({ key: k })).value; },
  async set(k, v) { await Preferences.set({ key: k, value: v }); },
  async del(k) { await Preferences.remove({ key: k }); },
  async getJSON(k, d) { try { return JSON.parse(await this.get(k)) ?? d; } catch { return d; } },
  async setJSON(k, v) { await this.set(k, JSON.stringify(v)); },
};

const sb = createClient(CONFIG.supabaseUrl, CONFIG.supabaseAnonKey, {
  auth: {
    storage: { getItem: (k) => store.get(k), setItem: (k, v) => store.set(k, v), removeItem: (k) => store.del(k) },
    persistSession: true, autoRefreshToken: true, detectSessionInUrl: false,
  },
});

// ---------------------------------------------------------------- state
const S = {
  user: null,
  status: null,       // from the server: {access, via, relink, hub_until, store_until}
  feed: null,
  feedFrom: null,     // 'live' | 'cache'
  tab: 'desk',
  chosen: [],         // speciality slugs for the Desk filter and alerts
  regions: [],        // area slugs for Careers and role alerts
  roleAlerts: false,  // new-role alerts on
  careers: null, careersFrom: null, careerSpecs: false,
  mine: false,        // Desk filter on?
  alertsOn: false,
  lastAlert: null,    // {at, items}
  busy: '',
  packages: null,
  note: '',
  showSignIn: false,  // a guest chose "Sign in" on the access screen
  focus: null,        // index of the one desk shown, or null for all
  openDesks: {},      // desk index -> showing every row
  hubPackages: [],    // Hub membership plans (RevenueCat offering "hub"); empty until the store products exist
  hubActive: false,   // this store account holds the "hub" entitlement
  hubAfterSignIn: false, // a guest chose a Hub plan and is confirming their email first
  hubLoggedIn: false, // the Hub web view holds a Hub login (its own cookie store)
  hubGroup: null,     // which Hub menu group is open: 'desks' | 'listen' | 'shiftkit'
  // 1.2.1
  offline: false,     // the last server call could not get through
  refreshing: false,  // Desk/Careers refresh in progress (inline, not a full-screen spinner)
  q: '',              // Desk search
  cq: '',             // Careers search
  onlyNew: false,     // Desk: rows marked new only
  view: 'desk',       // Desk sub-view: 'desk' | 'saved'
  saved: [],          // saved rows, on this phone only
  openSum: {},        // savedKey -> summary showing
};

const isGuest = () => !!(S.user && S.user.is_anonymous);

// A store, auth or plugin call that never answers must not freeze the app
// (App Review 12/12/2026: "unresponsive after launch"). Give up and carry on.
function within(promise, ms) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, no) => { timer = setTimeout(() => no(new Error('timeout')), ms); }),
  ]).finally(() => clearTimeout(timer));
}
const STORE_TIMEOUT = 8000;
const AUTH_TIMEOUT = 12000;

// ---------------------------------------------------------------- helpers
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const label = (slug) => (CONFIG.specialities.find((s) => s.slug === slug) || {}).label || slug;

async function api(action, extra = {}) {
  let data;
  try { ({ data } = await within(sb.auth.getSession(), AUTH_TIMEOUT)); }
  catch { S.offline = true; return { status: 0, body: { ok: false, why: 'offline' } }; }
  const token = data.session && data.session.access_token;
  if (!token) return { status: 401, body: { ok: false, why: 'login' } };
  // A weak signal can leave a request open for minutes; give up after API_TIMEOUT
  // and treat it as offline, so the saved copy shows instead of an endless spinner.
  const ctl = typeof AbortController === 'function' ? new AbortController() : null;
  const timer = ctl ? setTimeout(() => ctl.abort(), API_TIMEOUT) : null;
  try {
    const r = await fetch(CONFIG.supabaseUrl + '/functions/v1/livedesk', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', apikey: CONFIG.supabaseAnonKey, Authorization: 'Bearer ' + token },
      body: JSON.stringify({ action, ...extra }),
      signal: ctl ? ctl.signal : undefined,
    });
    S.offline = false;
    return { status: r.status, body: await r.json().catch(() => ({})) };
  } catch {
    S.offline = true;
    return { status: 0, body: { ok: false, why: 'offline' } };
  } finally {
    if (timer) clearTimeout(timer);
  }
}
const API_TIMEOUT = 15000;

function open(url) {
  const u = safeUrl(url);
  if (u) Browser.open({ url: u, presentationStyle: 'popover' });
}

function setBusy(msg) { S.busy = msg; render(); }

// Refresh in place: the Desk stays on screen with "Refreshing…" in the pill,
// instead of the whole screen turning into a spinner.
async function refreshNow() {
  if (S.refreshing || !S.user) return;
  S.refreshing = true; render();
  try {
    if (!S.status || !S.status.access) await loadStatus();
    if (S.tab === 'careers') { await loadCareers(); S.careersLoaded = true; } else await loadFeed();
  } finally { S.refreshing = false; render(); }
}

// ---------------------------------------------------------------- flows
async function loadStatus() {
  const r = await api('status');
  if (r.status === 200) { S.status = r.body; await store.setJSON('status', r.body); }
  // Offline or a server fault: keep the last known access rather than showing the
  // paywall to a member who simply has no signal.
  else if (r.status === 0 || r.status >= 500) S.status = S.status || await store.getJSON('status', null);
  return S.status;
}

async function loadFeed() {
  const r = await api('feed');
  if (r.status === 200 && r.body.feed) {
    S.feed = r.body.feed; S.feedFrom = 'live';
    await store.setJSON('feed', S.feed);
  } else if (r.status === 402) {
    S.status = { ...(S.status || {}), ...r.body, access: false };
  } else {
    S.feed = await store.getJSON('feed', null); S.feedFrom = S.feed ? 'cache' : null;
  }
}

async function loadCareers() {
  const r = await api('careers');
  if (r.status === 200 && r.body.careers) {
    S.careers = r.body.careers; S.careersFrom = 'live';
    await store.setJSON('careers', S.careers);
  } else {
    S.careers = await store.getJSON('careers', null); S.careersFrom = S.careers ? 'cache' : null;
  }
}

async function afterSignIn(user) {
  S.user = user; S.showSignIn = false; S.pendingEmail = '';
  if (NATIVE && CONFIG.revenueCatKey[PLATFORM]) {
    try { await within(Purchases.logIn({ appUserID: user.id }), STORE_TIMEOUT); } catch { /* offline: retried next launch */ }
  }
  await loadStatus();
  if (S.status && S.status.access) await loadFeed();
  // Show the app before asking the store for prices: the store can be slow.
  S.busy = ''; render();
  await loadOfferings();
  if (S.hubAfterSignIn && canBuyHub(user)) {
    S.hubAfterSignIn = false;
    S.note = 'Email confirmed. Choose your Hub plan below.';
    if (S.status && S.status.access) S.tab = 'account';
  }
  render();
  refreshHub();
  if (S.alertsOn) registerDevice();
}

const PERIOD = { MONTHLY: 'month', ANNUAL: 'year', WEEKLY: 'week', SIX_MONTH: '6 months', THREE_MONTH: '3 months' };

async function loadOfferings() {
  if (!NATIVE || !CONFIG.revenueCatKey[PLATFORM]) return;
  try {
    const o = await within(Purchases.getOfferings(), STORE_TIMEOUT);
    S.packages = (o.current?.availablePackages || []).map((p) => ({
      id: p.identifier,
      title: p.product.title || (PERIOD[p.packageType] === 'year' ? 'Annual' : 'Monthly'),
      price: p.product.priceString,
      period: PERIOD[p.packageType] || '',
    }));
    S.hubPackages = hubPlans(o);
  } catch { S.packages = []; S.hubPackages = []; }
  try { S.hubActive = hasHub((await within(Purchases.getCustomerInfo(), STORE_TIMEOUT)).customerInfo); } catch { /* offline */ }
}

// No account details needed to look at plans or subscribe (5.1.1(v)).
async function startAsGuest() {
  setBusy('Opening the Live Desk...');
  let data, error;
  try { ({ data, error } = await within(sb.auth.signInAnonymously(), AUTH_TIMEOUT)); } catch (e) { error = e; }
  S.busy = '';
  if (error || !data.user) { S.note = ''; S.showSignIn = true; render(); return; }
  await afterSignIn(data.user);
}

async function sendCode(email) {
  setBusy('Sending your code...');
  const { error } = await sb.auth.signInWithOtp({ email, options: { shouldCreateUser: true } });
  S.busy = '';
  if (error) { S.note = 'That did not work. Check the email address and try again.'; render(); return false; }
  S.note = '';
  return true;
}

async function verifyCode(email, code) {
  setBusy('Checking...');
  const { data, error } = await sb.auth.verifyOtp({ email, token: code, type: 'email' });
  S.busy = '';
  if (error || !data.user) { S.note = 'That code did not match, or it has expired. Try again.'; render(); return; }
  S.note = '';
  await afterSignIn(data.user);
}

async function connectHub() {
  await Browser.open({ url: CONFIG.hubLinkUrl, presentationStyle: 'popover' });
}

async function linkWithPass(pass) {
  try { await Browser.close(); } catch { /* already closed */ }
  setBusy('Connecting your Hub membership...');
  const r = await api('link', { pass });
  S.busy = '';
  if (r.status === 200) {
    S.status = r.body; S.note = '';
    await loadFeed(); S.tab = 'desk';
  } else {
    S.note = r.body.why === 'pass'
      ? 'The Hub did not confirm a membership that includes the Live Desk. If you think it should, contact us from the Account tab.'
      : 'Could not connect just now. Check your connection and try again.';
  }
  render();
}

async function subscribe(pkgId) {
  setBusy('Opening the store...');
  try {
    const offerings = await Purchases.getOfferings();
    const pkg = (offerings.current?.availablePackages || []).find((p) => p.identifier === pkgId);
    if (!pkg) throw new Error('package');
    await Purchases.purchasePackage({ aPackage: pkg });
    await waitForAccess();
  } catch (e) {
    S.busy = '';
    if (!(e && (e.userCancelled || e.code === '1'))) S.note = 'The purchase did not complete. You have not been charged.';
    render();
  }
}

async function restore() {
  setBusy('Restoring purchases...');
  try { await Purchases.restorePurchases(); await waitForAccess(); }
  catch { S.busy = ''; S.note = 'Nothing to restore on this store account.'; render(); }
}

// Hub membership (plan step D2). The membership is a Hub (WordPress) account
// under the app account's confirmed email; the server never trusts an email
// typed on the phone. Guests confirm an email with a one-time code first.
async function subscribeHub(pkgId) {
  if (!canBuyHub(S.user)) {
    S.hubAfterSignIn = true; S.showSignIn = true; S.withPassword = false; S.pendingEmail = '';
    S.note = 'Your Hub membership is tied to your Hub account, so you can use it on the website too. Confirm your email with a one-time code first.';
    render(); return;
  }
  setBusy('Opening the store...');
  try {
    const offerings = await Purchases.getOfferings();
    const o = offerings.all && offerings.all[HUB_OFFERING];
    const pkg = ((o && o.availablePackages) || []).find((p) => p.identifier === pkgId);
    if (!pkg) throw new Error('package');
    try { await Purchases.setEmail({ email: S.user.email }); } catch { /* the server uses the confirmed account email anyway */ }
    const { customerInfo } = await Purchases.purchasePackage({ aPackage: pkg });
    S.hubActive = hasHub(customerInfo);
    await waitForAccess();
    S.note = 'Your Hub membership is ready. Tap Open the Hub. If it says it is still being set up, try again in a minute.';
    S.tab = 'account'; render();
  } catch (e) {
    S.busy = '';
    if (!(e && (e.userCancelled || e.code === '1'))) S.note = 'The purchase did not complete. You have not been charged.';
    render();
  }
}

// One-time sign-in link to the Hub for a membership bought in the app.
async function openHub() {
  setBusy('Opening the Hub...');
  const r = await api('hub-login');
  S.busy = '';
  if (r.status === 200 && r.body.url) {
    // existing website account: the link is the Hub login page, not a one-time sign-in
    S.note = r.body.existing ? 'Sign in with your Hub password.' : '';
    render(); await showHub(r.body.url); return;
  }
  S.note = r.body.why === 'no-hub'
    ? 'No Hub membership bought in this app was found on this account. If you have just bought one, it can take a minute to set up.'
    : 'Could not open the Hub just now. Check your connection and try again.';
  render();
}

// A member through the website: the server matched the email they signed in with.
const webMember = () => !!(S.status && S.status.via === 'hub');

function hubCard() {
  if (!webMember() && !CONFIG.revenueCatKey[PLATFORM]) return '';
  if (S.hubActive || webMember()) {
    return `<section class="card feature"><h2>Hub membership</h2>
      <p>Every desk and tool on the Hub. Signed in as <b>${esc(S.user && S.user.email)}</b>${S.hubActive ? ', the same account on the website' : ''}.</p>
      <button id="openhub" class="btn">Open the Hub</button></section>`;
  }
  if (!S.hubPackages.length) return '';
  const plans = S.hubPackages.map((p) => `<button class="plan" data-hubplan="${esc(p.id)}"><b>${esc(p.title)}</b><span>${esc(p.price)} per ${esc(p.period)}</span></button>`).join('');
  return `<section class="card">
    <h2>Hub membership</h2>
    <p>The whole Medical Sales Intelligence Hub: every desk and tool, company reports, the Value Case Calculator and the weekly Rep's Briefing. The Live Desk is included.</p>
    <p class="small">Your membership is tied to your Hub account so you can use it on the website too.${canBuyHub(S.user) ? ` Hub account: <b>${esc(S.user.email)}</b>.` : ' You will confirm your email with a one-time code first.'}</p>
    ${plans}
    ${S.status && S.status.via === 'store' ? `<p class="small">The Hub includes the Live Desk. ${PLATFORM === 'ios' ? 'On iPhone your Live Desk subscription is replaced by the Hub one.' : 'After joining, cancel your Live Desk subscription in Google Play so you are not charged for both.'}</p>` : ''}
    <p class="small">Payment is charged to your ${PLATFORM === 'ios' ? 'Apple ID' : 'Google Play'} account. The subscription renews automatically unless cancelled at least 24 hours before the end of the current period. Manage or cancel in your ${PLATFORM === 'ios' ? 'App Store' : 'Google Play'} account settings.</p>
  </section>`;
}

// The store tells our server through RevenueCat's webhook, usually within seconds.
async function waitForAccess() {
  for (let i = 0; i < 10; i++) {
    await loadStatus();
    if (S.status && S.status.access) { await loadFeed(); S.busy = ''; S.tab = 'desk'; render(); return; }
    await new Promise((res) => setTimeout(res, 2000));
  }
  S.busy = '';
  S.note = 'Your purchase went through. Access can take a minute to arrive: tap Check again.';
  render();
}

async function registerDevice() {
  if (!NATIVE) return;
  try {
    const perm = await FirebaseMessaging.requestPermissions();
    if (perm.receive !== 'granted') {
      S.alertsOn = false; await store.set('alertsOn', '0');
      S.note = 'Alerts are switched off for this app in your phone settings.'; render(); return;
    }
    const { token } = await FirebaseMessaging.getToken();
    await store.set('pushToken', token);
    await api('device', { token, platform: PLATFORM, specialities: S.chosen, regions: S.regions, role_alerts: S.roleAlerts });
  } catch { /* retried on next launch */ }
}

async function alertsOff() {
  const token = await store.get('pushToken');
  if (token) await api('device-off', { token });
}

async function signOut() {
  if (S.alertsOn) await alertsOff();
  try { if (NATIVE && CONFIG.revenueCatKey[PLATFORM]) await Purchases.logOut(); } catch { /* anonymous already */ }
  await sb.auth.signOut();
  await store.del('feed'); await store.del('status');
  Object.assign(S, { user: null, status: null, feed: null, tab: 'desk', note: '', showSignIn: false });
  render();
}

async function deleteAccount() {
  setBusy('Deleting your account...');
  const r = await api('delete-account');
  if (r.status === 200) {
    S.busy = '';
    await signOut();
    S.saved = []; await store.del('saved');
    S.note = 'Your account and everything stored with it has been deleted. Any store subscription is managed in your store account settings.';
    render();
  } else {
    S.busy = ''; S.note = 'Could not delete just now. Check your connection and try again.'; render();
  }
}

// ---------------------------------------------------------------- views
const ICONS = {
  shield: '<path d="M12 2.5l8 3v6.2c0 5-3.4 9-8 10.3-4.6-1.3-8-5.3-8-10.3V5.5z"/><path d="M12 8v5"/><path d="M12 16.5h.01"/>',
  box: '<path d="M3 7.5l9-4.5 9 4.5v9L12 21l-9-4.5z"/><path d="M3 7.5l9 4.5 9-4.5"/><path d="M12 12v9"/>',
  doc: '<path d="M6 2.5h8l4 4v15H6z"/><path d="M14 2.5v4h4"/><path d="M9 11h6M9 14.5h6M9 18h4"/>',
  bars: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  pillar: '<path d="M3 9l9-5.5L21 9"/><path d="M5 9v9M9.5 9v9M14.5 9v9M19 9v9"/><path d="M3 21h18"/>',
  globe: '<circle cx="12" cy="12" r="9.5"/><path d="M2.5 12h19"/><path d="M12 2.5c2.6 2.6 3.9 5.8 3.9 9.5s-1.3 6.9-3.9 9.5c-2.6-2.6-3.9-5.8-3.9-9.5S9.4 5.1 12 2.5z"/>',
  pulse: '<path d="M2 12h4l3-7 4 14 3-7h6"/>',
  desk: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M3 9h18M8 13h8M8 16.5h5"/>',
  brief: '<rect x="3" y="7.5" width="18" height="12.5" rx="2.5"/><path d="M9 7.5V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5v2"/><path d="M3 13h18"/>',
  bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.2-4 4.3-6 8-6s6.8 2 8 6"/>',
  cal: '<rect x="3" y="5" width="18" height="16" rx="2.5"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  ask: '<path d="M4 5h16v11H9l-5 4z"/><path d="M10 9.5a2 2 0 1 1 2.5 2c-.5.2-.5.6-.5 1"/><path d="M12 14.5h.01"/>',
  down: '<path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 20h16"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/>',
  kit: '<rect x="3" y="7" width="18" height="13" rx="2.5"/><path d="M9 7V5h6v2M12 10.5v6M9 13.5h6"/>',
  tool: '<path d="M14.5 4.5a4 4 0 0 0-5 5L3 16l2 3 2-.5 6.5-6.5a4 4 0 0 0 5-5l-2.5 2.5-2.5-.5-.5-2.5z"/>',
  chev: '<path d="M9 5l7 7-7 7"/>',
};
const svg = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ''}</svg>`;

function header(sub) {
  return `<header class="top"><div class="eyebrow">Medical Sales Intelligence Hub</div><div class="brand">THE LIVE <span>DESK</span></div>${sub ? `<div class="sub">${sub}</div>` : ''}</header>`;
}

// UK time for the masthead clock, ticking once a second without a re-render.
function londonNow() {
  const d = new Date();
  const t = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(d);
  const day = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', weekday: 'long', day: 'numeric', month: 'long' }).format(d);
  return { t, day };
}
setInterval(() => {
  const el = document.getElementById('clock');
  if (el) el.firstChild.nodeValue = londonNow().t;
}, 1000);

function deskHeader() {
  const now = londonNow();
  const live = S.feedFrom === 'live';
  const asOf = S.feed ? stamp(S.feed.as_of) : '';
  const stale = !!(S.feed && isStale(S.feed.as_of));
  const say = !asOf ? (S.offline ? 'Offline' : 'Loading')
    : !live ? `Offline: last update ${asOf}`
      : stale ? `Not refreshed since ${asOf}` : `Updated ${asOf}`;
  return `<header class="top tall">
    <div class="eyebrow">Medical Sales Intelligence Hub</div>
    <div class="brand">THE LIVE <span>DESK</span></div>
    <div class="clockrow"><span class="clock" id="clock">${now.t}<small>LONDON</small></span><span class="today">${esc(now.day)}</span></div>
    <div class="live${live && !stale ? '' : ' off'}${live && stale ? ' stale' : ''}" role="status" aria-live="polite"><span class="dot" aria-hidden="true"></span>${esc(say)} · <button id="refresh" class="link inline" ${S.refreshing ? 'aria-busy="true" disabled' : ''}>${S.refreshing ? 'Refreshing…' : 'Refresh'}</button></div>
  </header>`;
}

function viewSignIn() {
  const sent = !!S.pendingEmail;
  return `<header class="top tall signin-hero"><div class="eyebrow">Medical Sales Intelligence Hub</div><div class="brand">THE LIVE <span>DESK</span></div><div class="sub">UK medtech and NHS market intelligence, live</div></header>
  <main class="pad">
    ${sent ? '' : `<ul class="perks"><li>MHRA alerts, recalls and supply notices</li><li>NICE guidance, tenders and NHS policy</li><li>Alerts at 9am, 12 noon and 4pm</li></ul>`}
    <h1>${sent ? 'Enter your code' : 'Sign in'}</h1>
    <p class="lead">${sent ? `We sent a 6-digit code to <b>${esc(S.pendingEmail)}</b>.` : 'Enter your email and we will send you a sign-in code. No password needed. Already a Hub member? Use your Hub email and you are in.'}</p>
    ${sent
      ? `<input id="code" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="Code">
         <button id="verify" class="btn">Sign in</button>
         <button id="back" class="link">Use a different email</button>`
      : S.withPassword
        ? `<input id="email" type="email" autocomplete="email" placeholder="you@company.com">
           <input id="password" type="password" autocomplete="current-password" placeholder="Password">
           <button id="pwsignin" class="btn">Sign in</button>
           <p class="small">Your Hub website password does not work here. Use an email code.</p>
           <button id="usecode" class="link">Sign in with an email code instead</button>`
        : `<input id="email" type="email" autocomplete="email" placeholder="you@company.com">
           <button id="send" class="btn">Send my code</button>
           <button id="usepw" class="link">I have a password</button>`}
    ${S.note ? `<p class="note" role="status">${esc(S.note)}</p>` : ''}
    <p class="small">By signing in you agree to the <a data-open="${CONFIG.termsUrl}">terms</a> and <a data-open="${CONFIG.privacyUrl}">privacy policy</a>.</p>
    ${sent ? '' : `<p class="small">Signing in is optional. You can subscribe without an account.</p><button id="guest" class="link">${isGuest() ? 'Back' : 'Continue without an account'}</button>`}
  </main>`;
}

function viewAccess() {
  const relink = S.status && S.status.relink;
  // Prices come from the store itself (App Store rule 3.1.2: show the real price and period).
  const plans = (S.packages || []).map((p) => `<button class="plan" data-plan="${esc(p.id)}"><b>${esc(p.title)}</b><span>${esc(p.price)}${p.period ? ' per ' + esc(p.period) : ''}</span></button>`).join('')
    || '<p class="small">Subscription options could not be loaded. Check your connection and reopen the app.</p>';
  return `${header()}
  <main class="pad">
    <h1>${relink ? 'Reconnect your Hub membership' : 'Get the Live Desk'}</h1>
    <section class="card feature">
      <h2>Hub member?</h2>
      <p>${relink ? 'Your Hub connection needs a quick monthly check.' : 'The Live Desk app is included in Hub membership.'} Sign in with your Hub email and you are in. Different email? Connect once.</p>
      <button id="hub" class="btn">${relink ? 'Reconnect' : 'Connect my Hub membership'}</button>
    </section>
    ${CONFIG.revenueCatKey[PLATFORM] ? `<section class="card">
      <h2>Subscribe</h2>
      <p>Every Live Desk panel, updated hourly, with alerts for your specialities.</p>
      ${plans}
      <p class="small">Payment is charged to your ${PLATFORM === 'ios' ? 'Apple ID' : 'Google Play'} account. The subscription renews automatically unless cancelled at least 24 hours before the end of the current period. Manage or cancel in your ${PLATFORM === 'ios' ? 'App Store' : 'Google Play'} account settings.</p>
      <button id="restore" class="link">Restore purchases</button>
      <button id="check" class="link">Check again</button>
    </section>` : ''}
    ${hubCard()}
    ${S.note ? `<p class="note" role="status">${esc(S.note)}</p>` : ''}
    ${isGuest() ? '<p class="small">No account needed. Already subscribed on another device? Tap Restore purchases.</p>' : ''}
    <p class="small"><a data-open="${CONFIG.termsUrl}">Terms of use</a> · <a data-open="${CONFIG.privacyUrl}">Privacy policy</a> · ${isGuest() ? '<button id="signin" class="link inline">Sign in</button>' : '<button id="signout" class="link inline">Sign out</button>'}</p>
  </main>`;
}

const SHOW = 3; // rows per desk before "Show all"

function storyCard({ panel, row }) {
  const th = deskTheme(panel);
  return `<a class="story" data-open="${esc(row.url)}" style="--c:var(--c-${th.c});--img:url(img/live-desk-theme-${th.img}.jpg)">
    <span class="wm">${svg(th.icon)}</span>
    <span class="story-top"><span class="ico sm">${svg(th.icon)}</span><span class="story-desk">${esc(shortTitle(panel.title))}</span>${row.new ? '<span class="chip new">NEW</span>' : ''}</span>
    <span class="story-t">${esc(row.title)}</span>
    <span class="story-meta">${row.badge ? `<span class="badge">${esc(row.badge)}</span>` : ''}${esc(shortDate(row.date))}${row.date ? ' · ' : ''}Read more ›</span>
  </a>`;
}

// Rows on screen by savedKey, so a Save or Summary tap finds the row it belongs to.
const ROWS = new Map();
function rowTools(r, desk) {
  const k = savedKey(r);
  if (!k) return '';
  ROWS.set(k, { row: r, desk });
  const on = isSaved(S.saved, r); const open = !!S.openSum[k];
  return `<div class="tools">
    ${r.summary ? `<button class="tool" data-sum="${esc(k)}" aria-expanded="${open}">${open ? 'Hide summary' : 'Summary'}</button>` : ''}
    <button class="tool save${on ? ' on' : ''}" data-save="${esc(k)}" aria-pressed="${on}" aria-label="${on ? 'Remove from saved' : 'Save for later'}: ${esc(r.title)}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3.5h12v17l-6-4-6 4z"/></svg>${on ? 'Saved' : 'Save'}</button>
  </div>${r.summary && open ? `<p class="sum">${esc(r.summary)}</p>` : ''}`;
}

function deskRow(r, th, desk = '') {
  if (r.kind === 'note') return `<li class="note-row">${esc(r.title)}</li>`;
  const members = r.kind === 'story' && r.members && r.members.length
    ? `<div class="members">${r.members.map((m, i) => `<a data-open="${esc(m.url)}">${i + 1}. ${esc(m.title || 'Notice')}</a>`).join('')}</div>` : '';
  return `<li class="row${r.new ? ' is-new' : ''}">
    <span class="ico sm">${svg(th.icon)}</span>
    <div class="row-body">
      <div class="meta">${r.new ? '<span class="chip new">NEW</span>' : ''}<span class="d">${esc(shortDate(r.date))}</span></div>
      <a class="t" data-open="${esc(r.url)}">${esc(r.title)}</a>
      ${r.badge ? `<div class="badge">${esc(r.badge)}</div>` : ''}
      ${r.use ? `<div class="use">Use it: ${esc(r.use)}</div>` : ''}
      ${members}
      ${rowTools(r, desk)}
    </div>
  </li>`;
}

function viewDesk() {
  if (!S.feed) {
    return `<main class="pad"><p class="lead">${S.feedFrom === null && S.offline ? 'No connection, and nothing saved on this phone yet. Try again when you are online.' : 'Loading the Live Desk...'}</p><button id="refresh" class="btn">Try again</button></main>`;
  }
  const all = filterFeed(S.feed, S.mine ? S.chosen : []);
  // The ticker track holds the items twice so the marquee loops without a gap;
  // the second copy is hidden from screen readers and the keyboard.
  const tick = (hidden) => (S.feed.ticker || []).map((t) => `<a class="tick" data-open="${esc(t.url)}"${hidden ? ' aria-hidden="true" tabindex="-1" data-dup' : ''}><span class="tag">${esc(t.tag)}</span>${t.badge ? `<b>${esc(t.badge)}</b> ` : ''}${esc(t.title)}</a>`).join('');
  const ticker = (S.feed.ticker || []).length ? `<div class="ticker" role="region" aria-label="Latest headlines"><div class="ticker-track" style="--dur:${Math.max(30, (S.feed.ticker || []).length * 7)}s">${tick(false)}${tick(true)}</div></div>` : '';
  const nc = newCount(all);
  const seg = (on, attr, text) => `<button class="seg ${on ? 'on' : ''}" ${attr} aria-pressed="${on}">${text}</button>`;
  const saved = S.view === 'saved';
  return `${ticker}
    <div class="filter" role="group" aria-label="Show">
      ${seg(!saved && !S.mine, 'data-mine="0"', 'All')}
      ${seg(!saved && S.mine, 'data-mine="1"', `My specialities${S.chosen.length ? ` (${S.chosen.length})` : ''}`)}
      ${seg(saved, 'data-view="saved"', `Saved${S.saved.length ? ` (${S.saved.length})` : ''}`)}
    </div>
    <div class="searchrow">
      <input id="q" type="search" enterkeyhint="search" autocomplete="off" placeholder="${saved ? 'Search saved items' : 'Search the desk'}" aria-label="${saved ? 'Search saved items' : 'Search the desk'}" value="${esc(S.q)}">
      ${saved ? '' : `<button class="count${nc ? '' : ' zero'}${S.onlyNew ? ' on' : ''}" data-onlynew aria-pressed="${S.onlyNew}" ${nc || S.onlyNew ? '' : 'disabled'}>${S.onlyNew ? 'New only ✕' : `${nc} new`}</button>`}
    </div>
    ${S.mine && !S.chosen.length && !saved ? '<p class="pad small">Pick your specialities in the Alerts tab.</p>' : ''}
    <div id="deskbody">${deskBody()}</div>`;
}

// Everything under the search box, re-drawn on its own while typing so the
// keyboard stays up.
function deskBody() {
  ROWS.clear();
  if (S.view === 'saved') return savedBody();
  const all = filterFeed(S.feed, S.mine ? S.chosen : []);
  const narrowed = !!(S.q.trim() || S.onlyNew);
  if (narrowed) {
    const hits = narrowFeed(all, { q: S.q, onlyNew: S.onlyNew });
    const n = hits.reduce((a, p) => a + p.rows.length, 0);
    return `<p class="rcount pad0" role="status">${n} item${n === 1 ? '' : 's'}${S.q.trim() ? ` for “${esc(S.q.trim())}”` : ''}${S.onlyNew ? ' marked new' : ''}</p>
      <main>${hits.map((p) => panelHtml(p, p.rows, all.findIndex((x) => x.title === p.title), false)).join('')
        || `<p class="empty">Nothing on the desk matches.${S.mine ? ' Try All instead of My specialities.' : ''}</p>`}</main>`;
  }
  if (S.focus !== null && !all[S.focus]) S.focus = null;
  const panels = S.focus === null ? all : [all[S.focus]];
  const tiles = all.map((p, i) => {
    const th = deskTheme(p); const rows = (p.rows || []).filter((r) => r.kind !== 'note');
    const n = rows.filter((r) => r.new).length;
    return `<button class="tile${S.focus === i ? ' on' : ''}" data-focus="${i}" aria-pressed="${S.focus === i}" style="--c:var(--c-${th.c})">
      <span class="ico" aria-hidden="true">${svg(th.icon)}</span>
      <span class="tile-t">${esc(shortTitle(p.title))}</span>
      <span class="tile-n">${rows.length} on the desk${n ? ` · <b>${n} new</b>` : ''}</span>
    </button>`;
  }).join('');
  const stories = topStories(panels, 8);
  const carousel = stories.length ? `<div class="sec-h"><h2>${S.focus === null ? 'Top stories' : 'Latest'}</h2><span class="small" aria-hidden="true">Swipe ›</span></div>
    <div class="stories">${stories.map(storyCard).join('')}</div>` : '';
  const body = panels.length ? panels.map((p) => {
    const i = all.indexOf(p); const rows = p.rows || []; const open = S.focus !== null || S.openDesks[i];
    return panelHtml(p, open ? rows : rows.slice(0, SHOW), i, !open);
  }).join('')
    : '<p class="empty">Nothing in your specialities on the desk right now. Switch to All to see everything.</p>';
  return `${carousel}
    ${tiles ? `<div class="sec-h"><h2>On the desk</h2>${S.focus !== null ? '<button class="link inline" data-focus="all">Show every desk</button>' : ''}</div><div class="tiles">${tiles}</div>` : ''}
    <main>${body}</main>`;
}

function panelHtml(p, shown, i, canMore) {
  const th = deskTheme(p); const total = (p.rows || []).filter((r) => r.kind !== 'note').length;
  const more = canMore ? total - shown.filter((r) => r.kind !== 'note').length : 0;
  return `<section class="panel" id="p${i}" style="--c:var(--c-${th.c})" aria-label="${esc(shortTitle(p.title))}">
    <div class="band" style="--img:url(img/live-desk-theme-${th.img}.jpg)"><span class="ico" aria-hidden="true">${svg(th.icon)}</span><div><h2>${esc(p.title)}</h2></div></div>
    <ul>${shown.map((r) => deskRow(r, th, p.title)).join('')}</ul>
    ${more > 0 ? `<button class="more" data-more="${i}">Show all ${total} ›</button>` : ''}
  </section>`;
}

function savedBody() {
  const list = narrowFeed([{ title: '', rows: S.saved.map((x) => ({ kind: 'item', ...x })) }], { q: S.q });
  const rows = list.length ? list[0].rows : [];
  if (!S.saved.length) {
    return `<p class="empty">Nothing saved yet. Tap <b>Save</b> on any item to keep it here for a meeting or a follow-up. Saved items stay on this phone and open offline.</p>`;
  }
  const items = rows.map((r) => {
    const th = deskTheme({ title: r.desk });
    return `<li class="row"><span class="ico sm" style="--c:var(--c-${th.c})" aria-hidden="true">${svg(th.icon)}</span><div class="row-body">
      <div class="meta">${r.desk ? `<span class="d">${esc(shortTitle(r.desk))}</span>` : ''}${r.date ? `<span class="d">${esc(shortDate(r.date))}</span>` : ''}</div>
      ${r.url ? `<a class="t" data-open="${esc(r.url)}">${esc(r.title)}</a>` : `<span class="t">${esc(r.title)}</span>`}
      ${r.badge ? `<div class="badge">${esc(r.badge)}</div>` : ''}
      ${rowTools(r, r.desk)}
    </div></li>`;
  }).join('');
  return `<p class="rcount pad0">${rows.length} saved${S.q.trim() ? ` matching “${esc(S.q.trim())}”` : ''} · on this phone only</p>
    <main>${items ? `<section class="panel"><ul>${items}</ul></section>` : '<p class="empty">No saved items match.</p>'}</main>`;
}

// "NICE GUIDANCE — NEW" -> "NICE guidance" for the stat chips.
function shortTitle(t) {
  const s = String(t || '').split(/\s+[—–-]\s+/)[0].trim();
  const t2 = s.toLowerCase().replace(/\b(mhra|nice|nhs|dhsc|icb|uk)\b/g, (m) => m.toUpperCase())
    .replace(/\b(england|scotland|wales|ireland)\b/g, (m) => m.charAt(0).toUpperCase() + m.slice(1));
  return t2.charAt(0).toUpperCase() + t2.slice(1);
}

const careerAge = (c) => (c && c.dataAsOf ? shortDate(c.dataAsOf) : '');

function viewCareers() {
  const c = S.careers;
  const areas = (c && c.regions) || [];
  const chip = (slug, text, on, attr) => `<button class="area ${on ? 'on' : ''}" ${attr}="${esc(slug)}" aria-pressed="${on}">${esc(text)}</button>`;
  const head = `<main class="pad"><h1>Careers</h1>
    <p class="lead">Medical sales and related roles, read from each employer's own careers page.</p>`;
  if (!c) {
    return `${head}<p class="lead">${S.careersFrom === null && (S.careersLoaded || S.offline) ? 'No connection, and nothing saved on this phone yet. Try again when you are online.' : 'Loading roles...'}</p><button id="careers-refresh" class="btn">Try again</button></main>`;
  }
  const picked = S.careerSpecs ? S.chosen : [];
  const roles = searchCareers(rankCareers(filterCareers(c, S.regions, picked), S.regions), S.cq);
  const areaChips = areas.map((a) => chip(a.slug, a.label, S.regions.includes(a.slug), 'data-region')).join('');
  return `${head}
    <input id="cq" type="search" enterkeyhint="search" autocomplete="off" placeholder="Search roles, companies, places" aria-label="Search roles" value="${esc(S.cq)}">
    <div class="areas" role="group" aria-label="Areas">${areaChips}</div>
    <p class="small">${S.regions.length ? 'Showing your areas, plus roles that do not state one.' : 'Pick your areas, or leave none for the whole UK.'}</p>
    <div class="seg2" role="group" aria-label="Specialities"><button class="seg ${S.careerSpecs ? '' : 'on'}" data-cspec="0" aria-pressed="${!S.careerSpecs}">All specialities</button><button class="seg ${S.careerSpecs ? 'on' : ''}" data-cspec="1" aria-pressed="${S.careerSpecs}">My specialities${S.chosen.length ? ` (${S.chosen.length})` : ''}</button></div>
    ${S.careerSpecs && !S.chosen.length ? '<p class="small">Pick your specialities in the Alerts tab.</p>' : ''}
    <div id="rolelist">${roleList(roles, areas, c)}</div>
    <p class="small">${esc(c.source || '')} Only employers whose careers page lists roles one by one are included, so this is not every vacancy in the UK.</p>
    <p class="small"><a data-open="${esc(c.hub || '')}">All careers on the Hub</a></p>
  </main>`;
}

function roleList(roles, areas, c) {
  const rows = roles.map((r) => {
    const where = (r.regions || []).length ? (r.regions.map((x) => (areas.find((a) => a.slug === x) || {}).label || x).join(', ')) : 'Area not stated';
    return `<a class="rrole" data-open="${esc(r.url)}">
      <div class="rt">${esc(r.title)}</div>
      <div class="rm">${esc(r.company)} · ${esc(where)}${r.location && /\S/.test(r.location) && !/^\d+ Locations$/.test(r.location) ? ` · ${esc(r.location)}` : ''}</div>
      ${r.kind ? `<span class="tagpill">${esc(r.kind)}</span>` : ''}</a>`;
  }).join('');
  return `<p class="rcount" role="status">${roles.length} role${roles.length === 1 ? '' : 's'}${S.cq.trim() ? ` for “${esc(S.cq.trim())}”` : ''}${S.careersFrom === 'cache' ? ' (offline copy)' : ''} · checked ${esc(careerAge(c))}</p>
    ${rows || `<p class="lead">${S.cq.trim() ? 'No roles match that search.' : 'No roles match right now. New roles appear when an employer lists one.'}</p>`}`;
}

function viewAlerts() {
  const items = (S.lastAlert && S.lastAlert.items) || [];
  const boxes = CONFIG.specialities.map((s) => `<label class="spec"><input type="checkbox" value="${esc(s.slug)}" ${S.chosen.includes(s.slug) ? 'checked' : ''}> ${esc(s.label)}</label>`).join('');
  return `<main class="pad">
    <h1>Alerts</h1>
    <p class="lead">Only when something new lands in your specialities.</p>
    <div class="times"><span><small>MORNING</small>9am</span><span><small>MIDDAY</small>12 noon</span><span><small>AFTERNOON</small>4pm</span></div>
    <label class="toggle"><input id="alerts" type="checkbox" role="switch" ${S.alertsOn ? 'checked' : ''}> Alerts on</label>
    ${items.length ? `<section class="card"><h2>Latest alert</h2><ul class="plain">${items.map((i) => `<li><a data-open="${esc(i.u)}">${esc(i.t)}</a>${i.sp ? `<span class="small"> ${esc(i.sp)}</span>` : ''}</li>`).join('')}</ul></section>` : ''}
    <label class="toggle"><input id="rolealerts" type="checkbox" role="switch" ${S.roleAlerts ? 'checked' : ''}> New role alerts</label>
    <p class="small">When a new role appears in your areas and specialities. Turning this on also turns Alerts on. Choose your areas in the Careers tab.</p>
    <h2 style="margin-top:20px">Your specialities</h2>
    <p class="small">${S.chosen.length ? `${S.chosen.length} chosen · <button id="clearspecs" class="link inline">Clear all</button>` : 'None ticked means every speciality.'}</p>
    <div class="specs" role="group" aria-label="Your specialities">${boxes}</div>
    ${S.note ? `<p class="note" role="status">${esc(S.note)}</p>` : ''}
  </main>`;
}

function viewAccount() {
  const st = S.status || {};
  const via = st.via === 'hub' ? `Hub membership, checked until ${esc(shortDate(st.hub_until))}`
    : st.via === 'store' ? `Subscription, renews or ends ${esc(shortDate(st.store_until))}` : 'No access';
  return `<main class="pad">
    <h1>Account</h1>
    <section class="card"><p><b>${isGuest() ? 'No account (guest)' : esc(S.user && S.user.email)}</b></p><p>${via}</p>
      ${isGuest() ? '<p class="small">To use the Live Desk on another phone or tablet, install the app there and tap Restore purchases with the same store account. Signing in is optional.</p>' : ''}</section>
    ${st.via === 'store' ? `<button id="manage" class="btn ghost">Manage subscription</button>` : ''}
    ${hubCard()}
    ${st.via === 'hub' ? '' : '<button id="hub" class="btn ghost">Connect Hub membership</button>'}
    ${CONFIG.revenueCatKey[PLATFORM] ? '<button id="restore" class="btn ghost">Restore purchases</button>' : ''}
    <p class="small"><a data-open="${CONFIG.supportUrl}">Help and contact</a> · <a data-open="${CONFIG.privacyUrl}">Privacy policy</a> · <a data-open="${CONFIG.termsUrl}">Terms</a></p>
    ${isGuest() ? '' : '<button id="signout" class="btn ghost">Sign out</button>'}
    <button id="delete" class="link danger">${isGuest() ? 'Delete this guest account' : 'Delete my account'}</button>
    ${S.note ? `<p class="note" role="status">${esc(S.note)}</p>` : ''}
    <p class="small">Version ${esc(CONFIG.version)}</p>
  </main>`;
}

function tabs() {
  const t = (k, l, i) => `<button class="tab ${S.tab === k ? 'on' : ''}" data-tab="${k}"${S.tab === k ? ' aria-current="page"' : ''}>${svg(i)}${l}</button>`;
  return `<nav class="tabs" aria-label="Main">${t('desk', 'Desk', 'desk')}${t('hub', 'Hub', 'pillar')}${t('careers', 'Careers', 'brief')}${t('alerts', 'Alerts', 'bell')}${t('account', 'Account', 'user')}</nav>`;
}

// ---------------------------------------------------------------- the Hub tab
async function refreshHub() {
  if (!NATIVE) return;
  try { S.hubLoggedIn = !!(await HubView.status()).loggedIn; } catch { S.hubLoggedIn = false; }
  if (S.tab === 'hub' && !S.busy) render();
}

async function showHub(url) {
  if (!NATIVE) { open(url); return; }
  await HubView.open({ url });
}

function hubRow(key, label, icon, extra = '') {
  return `<button class="hubrow" data-hub="${esc(key)}">${icon ? `<span class="ico sm">${svg(icon)}</span>` : ''}<span class="hubrow-l">${esc(label)}</span>${extra}<span class="chev">${svg('chev')}</span></button>`;
}

function hubGroupRows(group) {
  if (group === 'desks') {
    const list = deskList(CONFIG.specialities, S.chosen);
    const mine = list.filter((d) => d.mine);
    return (mine.length ? `<p class="hubsub">Your specialities</p>${mine.map((d) => hubRow(d.key, d.label)).join('')}<p class="hubsub">All desks</p>` : '')
      + list.filter((d) => !d.mine).map((d) => hubRow(d.key, d.label)).join('')
      + (mine.length ? '' : '<p class="small">Pick your specialities in the Alerts tab to see their desks first.</p>');
  }
  return (HUB_GROUPS[group] || []).map((m) => hubRow(m.key, m.label)).join('');
}

function viewHub() {
  if (!S.hubLoggedIn) {
    return `<main class="pad">
      <h1>The Hub</h1>
      <p class="lead">Every Hub desk and tool, inside the app, for Hub members.</p>
      ${S.hubActive || webMember() ? '' : `<section class="card feature">
        <h2>Hub member?</h2>
        <p>Log in once with your Hub details. The app keeps you logged in.</p>
        <button class="btn" data-hub="login">Log in to the Hub</button>
      </section>`}
      ${hubCard()}
      ${S.note ? `<p class="note" role="status">${esc(S.note)}</p>` : ''}
    </main>`;
  }
  const rows = HUB_MENU.map((m) => {
    if (!m.group) return hubRow(m.key, m.label, m.icon);
    const openNow = S.hubGroup === m.group;
    return `<button class="hubrow ${openNow ? 'open' : ''}" data-hubgroup="${m.group}"><span class="ico sm">${svg(m.icon)}</span><span class="hubrow-l">${esc(m.label)}</span><span class="chev">${svg('chev')}</span></button>`
      + (openNow ? `<div class="hubgroup">${hubGroupRows(m.group)}</div>` : '');
  }).join('');
  return `<main class="pad">
    <h1>The Hub</h1>
    <nav class="hubmenu">${rows}</nav>
    <button class="link" data-hub="signout">Sign out of the Hub</button>
    ${S.note ? `<p class="note" role="status">${esc(S.note)}</p>` : ''}
  </main>`;
}

function viewOffline() {
  return `${header()}<main class="pad">
    <h1>No connection</h1>
    <p class="lead">The Live Desk could not reach the server, and this phone has no saved copy yet. Check your signal or Wi-Fi and try again.</p>
    <button id="retry" class="btn">Try again</button>
  </main>`;
}

// Links drawn as <a data-open> have no href (the app opens them in its own
// browser), so give them a link role and a tab stop for VoiceOver and keyboards.
function linkA11y(root) {
  root.querySelectorAll('a[data-open]:not([data-dup])').forEach((a) => { a.setAttribute('role', 'link'); a.tabIndex = 0; });
}

function render() {
  let html;
  if (S.busy) html = `${header()}<main class="pad center" role="status" aria-live="polite"><div class="spinner" aria-hidden="true"></div><p>${esc(S.busy)}</p></main>`;
  else if (S.user && !S.showSignIn && !S.status && S.offline) html = viewOffline();
  else if (!S.user || S.showSignIn) html = viewSignIn();
  else if (!S.status || !S.status.access) html = viewAccess();
  else html = (S.tab === 'desk' ? deskHeader() : header()) + ({ desk: viewDesk, hub: viewHub, careers: viewCareers, alerts: viewAlerts, account: viewAccount }[S.tab])() + tabs();
  $app.innerHTML = html;
  linkA11y($app);
}

// ---------------------------------------------------------------- events
$app.addEventListener('click', async (e) => {
  const el = e.target.closest('button, a, [data-open]');
  if (!el) return;
  if (el.dataset.open !== undefined) { e.preventDefault(); open(el.dataset.open); return; }
  if (el.dataset.hubgroup) { S.hubGroup = S.hubGroup === el.dataset.hubgroup ? null : el.dataset.hubgroup; render(); return; }
  if (el.dataset.hub) {
    const key = el.dataset.hub;
    if (key === 'signout') {
      if (NATIVE) await HubView.signOut();
      S.hubLoggedIn = false; S.hubGroup = null; S.note = 'Signed out of the Hub on this phone.'; render(); return;
    }
    const path = pathFor(key, CONFIG.specialities);
    if (path) await showHub(hubUrl(path));
    return;
  }
  if (el.dataset.focus !== undefined) {
    const f = el.dataset.focus === 'all' || S.focus === Number(el.dataset.focus) ? null : Number(el.dataset.focus);
    S.focus = f; render();
    const t = f === null ? null : document.querySelector('.stories');
    if (t) t.scrollIntoView({ behavior: 'smooth', block: 'start' });
    return;
  }
  if (el.dataset.region !== undefined) {
    const v = el.dataset.region;
    S.regions = S.regions.includes(v) ? S.regions.filter((x) => x !== v) : [...S.regions, v];
    await store.setJSON('regions', S.regions); render();
    if (S.alertsOn) registerDevice();
    return;
  }
  if (el.dataset.cspec !== undefined) { S.careerSpecs = el.dataset.cspec === '1'; await store.set('careerSpecs', S.careerSpecs ? '1' : '0'); render(); return; }
  if (el.id === 'careers-refresh') { refreshNow(); return; }
  if (el.dataset.save !== undefined) {
    const hit = ROWS.get(el.dataset.save);
    if (hit) { S.saved = toggleSaved(S.saved, hit.row, hit.desk); await store.setJSON('saved', S.saved); redrawDesk(); }
    return;
  }
  if (el.dataset.sum !== undefined) { const k = el.dataset.sum; S.openSum[k] = !S.openSum[k]; redrawDesk(); return; }
  if (el.dataset.view !== undefined) { S.view = el.dataset.view; S.focus = null; render(); return; }
  if (el.dataset.onlynew !== undefined) { S.onlyNew = !S.onlyNew; S.focus = null; render(); return; }
  if (el.dataset.more !== undefined) { S.openDesks[el.dataset.more] = true; render(); return; }
  if (el.dataset.jump) { const t = document.getElementById(el.dataset.jump); if (t) t.scrollIntoView({ behavior: 'smooth', block: 'start' }); return; }
  if (el.dataset.tab) {
    S.tab = el.dataset.tab; S.note = ''; render(); window.scrollTo(0, 0);
    if (S.tab === 'hub') refreshHub();
    if (S.tab === 'careers') { await loadCareers(); S.careersLoaded = true; render(); }
    return;
  }
  if (el.dataset.mine !== undefined) { S.mine = el.dataset.mine === '1'; S.view = 'desk'; S.focus = null; await store.set('mine', S.mine ? '1' : '0'); render(); return; }
  if (el.dataset.plan) { subscribe(el.dataset.plan); return; }
  if (el.dataset.hubplan) { subscribeHub(el.dataset.hubplan); return; }
  switch (el.id) {
    case 'send': {
      const email = (document.getElementById('email').value || '').trim().toLowerCase();
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) { S.note = 'Enter a valid email address.'; render(); return; }
      if (await sendCode(email)) { S.pendingEmail = email; render(); }
      return;
    }
    case 'verify': {
      const code = (document.getElementById('code').value || '').replace(/\D/g, '');
      if (code.length < 6) { S.note = 'Enter the code from the email.'; render(); return; }
      verifyCode(S.pendingEmail, code); return;
    }
    case 'back': S.pendingEmail = ''; S.note = ''; render(); return;
    // Password sign-in exists for accounts given a password in Supabase, such
    // as the App Review demo account (README). Everyone else uses a code.
    case 'usepw': S.withPassword = true; S.note = ''; render(); return;
    case 'usecode': S.withPassword = false; S.note = ''; render(); return;
    case 'pwsignin': {
      const email = (document.getElementById('email').value || '').trim().toLowerCase();
      const password = document.getElementById('password').value || '';
      setBusy('Signing in...');
      const { data, error } = await sb.auth.signInWithPassword({ email, password });
      S.busy = '';
      if (error || !data.user) { S.note = passwordErrorNote(error); render(); return; }
      S.note = ''; await afterSignIn(data.user); return;
    }
    case 'signin': S.showSignIn = true; S.withPassword = false; S.pendingEmail = ''; S.note = ''; render(); return;
    case 'guest':
      S.note = ''; S.hubAfterSignIn = false;
      if (isGuest()) { S.showSignIn = false; render(); } else startAsGuest();
      return;
    case 'hub': connectHub(); return;
    case 'openhub': openHub(); return;
    case 'restore': restore(); return;
    case 'check': setBusy('Checking...'); await waitForAccess(); return;
    case 'refresh': refreshNow(); return;
    case 'retry': setBusy('Connecting...'); S.busy = ''; await afterSignIn(S.user); return;
    case 'clearspecs':
      S.chosen = []; await store.setJSON('chosen', S.chosen); render();
      if (S.alertsOn) registerDevice();
      return;
    case 'manage': open(PLATFORM === 'ios' ? 'https://apps.apple.com/account/subscriptions' : 'https://play.google.com/store/account/subscriptions'); return;
    case 'signout': signOut(); return;
    case 'delete':
      if (window.confirm('Delete your Live Desk account and everything stored with it? This cannot be undone. A store subscription must be cancelled separately in your store account.')) deleteAccount();
      return;
    default:
  }
});

// Redraw only what sits under the search box (keeps focus and the keyboard),
// plus the Saved count in the filter row.
function redrawDesk() {
  const body = document.getElementById('deskbody');
  if (!body) { render(); return; }
  const y = window.scrollY;
  body.innerHTML = deskBody(); linkA11y(body);
  const segSaved = $app.querySelector('[data-view="saved"]');
  if (segSaved) segSaved.textContent = `Saved${S.saved.length ? ` (${S.saved.length})` : ''}`;
  window.scrollTo(0, y);
}

$app.addEventListener('input', (e) => {
  if (e.target.id === 'q') { S.q = e.target.value; redrawDesk(); }
  if (e.target.id === 'cq') {
    S.cq = e.target.value;
    const list = document.getElementById('rolelist'); const c = S.careers;
    if (list && c) {
      const picked = S.careerSpecs ? S.chosen : [];
      list.innerHTML = roleList(searchCareers(rankCareers(filterCareers(c, S.regions, picked), S.regions), S.cq), c.regions || [], c);
      linkA11y(list);
    }
  }
});

$app.addEventListener('keydown', (e) => {
  if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('a[data-open]')) { e.preventDefault(); e.target.click(); }
  if (e.key === 'Enter' && (e.target.id === 'q' || e.target.id === 'cq')) e.target.blur();
});

// Pull to refresh on the Desk and Careers tabs.
const ptr = document.createElement('div');
ptr.className = 'ptr'; ptr.setAttribute('aria-hidden', 'true');
document.body.appendChild(ptr);
let pullFrom = null; let pulled = 0;
const PULL = 70;
const canPull = () => S.user && S.status && S.status.access && !S.busy && !S.refreshing && (S.tab === 'desk' || S.tab === 'careers');
window.addEventListener('touchstart', (e) => {
  pullFrom = window.scrollY <= 0 && canPull() && !e.target.closest('.stories, .ticker, input') ? e.touches[0].clientY : null; pulled = 0;
}, { passive: true });
window.addEventListener('touchmove', (e) => {
  if (pullFrom === null) return;
  pulled = Math.max(0, e.touches[0].clientY - pullFrom);
  ptr.textContent = pulled > PULL ? 'Release to refresh' : 'Pull to refresh';
  ptr.style.transform = `translate(-50%, ${Math.min(pulled, PULL + 30) - 50}px)`;
  ptr.classList.toggle('show', pulled > 12);
}, { passive: true });
window.addEventListener('touchend', () => {
  if (pullFrom !== null && pulled > PULL) refreshNow();
  pullFrom = null; pulled = 0; ptr.classList.remove('show'); ptr.style.transform = '';
});

$app.addEventListener('change', async (e) => {
  if (e.target.id === 'alerts') {
    S.alertsOn = e.target.checked; await store.set('alertsOn', S.alertsOn ? '1' : '0');
    if (S.alertsOn) await registerDevice(); else await alertsOff();
    render(); return;
  }
  if (e.target.id === 'rolealerts') {
    S.roleAlerts = e.target.checked; await store.set('roleAlerts', S.roleAlerts ? '1' : '0');
    if (S.roleAlerts && !S.alertsOn) { S.alertsOn = true; await store.set('alertsOn', '1'); }
    if (S.alertsOn) await registerDevice();
    render(); return;
  }
  if (e.target.closest('.specs')) {
    S.chosen = [...document.querySelectorAll('.specs input:checked')].map((i) => i.value);
    await store.setJSON('chosen', S.chosen);
    if (S.alertsOn) registerDevice();
  }
});

// ---------------------------------------------------------------- start
async function start() {
  // Put the app's own loading screen up and drop the launch image straight away.
  // Nothing below may hold the launch image on screen.
  setBusy('Opening the Live Desk...');
  if (NATIVE) SplashScreen.hide();
  if (NATIVE) {
    try { await StatusBar.setStyle({ style: Style.Dark }); } catch { /* not all devices */ }
    HubView.addListener('closed', refreshHub);
    App.addListener('appUrlOpen', ({ url }) => { const p = passFromLink(url); if (p) linkWithPass(p); });
    App.addListener('resume', async () => { if (S.user && S.status && S.status.access && S.tab === 'desk') { await loadFeed(); render(); } else if (S.user && S.status && S.status.access && S.tab === 'careers') { await loadCareers(); render(); } });
    if (CONFIG.revenueCatKey[PLATFORM]) {
      try { await within(Purchases.configure({ apiKey: CONFIG.revenueCatKey[PLATFORM] }), STORE_TIMEOUT); } catch { /* shown as no plans */ }
    }
    FirebaseMessaging.addListener('tokenReceived', async ({ token }) => {
      await store.set('pushToken', token);
      if (S.user && S.alertsOn) api('device', { token, platform: PLATFORM, specialities: S.chosen, regions: S.regions, role_alerts: S.roleAlerts });
    });
    const keep = async (n) => {
      const items = itemsFromNotification(n && n.data);
      if (items.length) { S.lastAlert = { at: Date.now(), items }; await store.setJSON('lastAlert', S.lastAlert); }
    };
    FirebaseMessaging.addListener('notificationReceived', ({ notification }) => keep(notification));
    FirebaseMessaging.addListener('notificationActionPerformed', async ({ notification }) => {
      await keep(notification); S.tab = 'alerts'; render();
    });
    if (PLATFORM === 'android') {
      try { await FirebaseMessaging.createChannel({ id: 'alerts', name: 'Live Desk alerts', importance: 4 }); } catch { /* exists */ }
    }
  }
  S.chosen = await store.getJSON('chosen', []);
  S.mine = (await store.get('mine')) === '1';
  S.regions = await store.getJSON('regions', []);
  S.roleAlerts = (await store.get('roleAlerts')) === '1';
  S.careerSpecs = (await store.get('careerSpecs')) === '1';
  S.careers = await store.getJSON('careers', null); S.careersFrom = S.careers ? 'cache' : null;
  S.alertsOn = (await store.get('alertsOn')) === '1';
  S.lastAlert = await store.getJSON('lastAlert', null);
  S.saved = await store.getJSON('saved', []); if (!Array.isArray(S.saved)) S.saved = [];
  S.feed = await store.getJSON('feed', null); S.feedFrom = S.feed ? 'cache' : null;

  let data;
  try { ({ data } = await within(sb.auth.getSession(), AUTH_TIMEOUT)); }
  catch {
    // Do not start a guest session over a sign-in that only failed to load.
    S.busy = ''; S.showSignIn = true; S.note = 'Could not connect. Close the app and open it again, or sign in.'; render();
    return;
  }
  if (data.session && data.session.user) await afterSignIn(data.session.user);
  else await startAsGuest();
}

start();
