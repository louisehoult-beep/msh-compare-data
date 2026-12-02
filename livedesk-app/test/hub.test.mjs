import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { HUB_MENU, HUB_GROUPS, deskList, pathFor, hubUrl, linkAction, isSellingPath } from '../src/hub-menu.js';

const read = (p) => readFileSync(new URL(p, import.meta.url), 'utf8');
const SPECS = [
  { slug: 'urology', label: 'Urology' },
  { slug: 'stroke', label: 'Stroke' },
  { slug: 'audiology-and-hearing', label: 'Audiology and Hearing' },
  { slug: 'renal', label: 'Renal' },
];

test('Hub menu has every section, in order', () => {
  assert.deepEqual(HUB_MENU.map((m) => m.label), ['My Hub', 'Speciality desks', 'Calendar', 'Ask the Hub', 'Downloads', 'Podcasts and The Radar', 'Shift Kit', 'Tools']);
  assert.equal(hubUrl(pathFor('myhub')), 'https://medsalesintelligencehub.co.uk/medical-sales-hub/my-hub/');
  assert.equal(pathFor('calendar'), '/medical-sales-hub/calendar/');
  assert.equal(pathFor('radar'), '/medical-sales-hub/the-radar/');
  assert.equal(pathFor('ivrates'), '/medical-sales-hub/shift-kit-iv-rates/');
  assert.equal(pathFor('login'), '/login/');
  assert.equal(pathFor('nope'), null);
});

test('no menu entry is a selling page', () => {
  const paths = [...HUB_MENU.map((m) => m.path).filter(Boolean), ...Object.values(HUB_GROUPS).flat().map((m) => m.path), ...deskList(SPECS).map((d) => d.path)];
  for (const p of paths) assert.equal(isSellingPath(p), false, p);
  assert.equal(isSellingPath('/join-the-hub/'), true);
  assert.equal(isSellingPath('/checkout/'), true);
});

test('chosen desks come first, the rest A to Z', () => {
  const d = deskList(SPECS, ['stroke', 'urology', 'gone']);
  assert.deepEqual(d.map((x) => x.label), ['Stroke', 'Urology', 'Audiology and Hearing', 'Renal']);
  assert.deepEqual(d.map((x) => x.mine), [true, true, false, false]);
  assert.equal(d[0].path, '/medical-sales-hub/stroke/');
  assert.equal(pathFor('desk:stroke', SPECS), '/medical-sales-hub/stroke/');
  assert.equal(pathFor('desk:../../wp-admin', SPECS), null);
  assert.deepEqual(deskList(SPECS).map((x) => x.label), ['Audiology and Hearing', 'Renal', 'Stroke', 'Urology']);
});

test('link rules', () => {
  const H = 'https://medsalesintelligencehub.co.uk';
  assert.equal(linkAction(H + '/medical-sales-hub/urology/'), 'stay');
  assert.equal(linkAction('https://www.medsalesintelligencehub.co.uk/login/'), 'stay');
  assert.equal(linkAction('https://elevateandthrive.uk/sso-bridge/?msh_token=x&redirect_to=y'), 'stay');
  assert.equal(linkAction('https://elevateandthrive.uk/courses/'), 'outside');
  assert.equal(linkAction('http://elevateandthrive.uk/sso-bridge/'), 'outside');
  assert.equal(linkAction('https://www.nice.org.uk/guidance'), 'outside');
  assert.equal(linkAction(H + '/medical-sales-hub/ask/', { newWindow: true }), 'outside');
  assert.equal(linkAction(H + '/wp-content/uploads/report.pdf'), 'share');
  assert.equal(linkAction(H + '/download?id=3', { mime: 'application/pdf' }), 'share');
  assert.equal(linkAction(H + '/cal/feed.ics'), 'calendar');
  assert.equal(linkAction('blob:https://medsalesintelligencehub.co.uk/1234', { mime: 'text/calendar;charset=utf-8' }), 'calendar');
  assert.equal(linkAction('mailto:hello@example.com'), 'app');
  assert.equal(linkAction('tel:+441234'), 'app');
});

// The native views carry the same rules; keep them in step.
const ANDROID = read('../android/app/src/main/java/uk/co/medsalesintelligencehub/livedesk/HubWebActivity.java');
const IOS = read('../ios/App/App/HubView.swift');

test('native views keep the login bridge and the app user agent', () => {
  for (const src of [ANDROID, IOS]) {
    assert.match(src, /"\/sso-bridge"/);
    assert.match(src, /"elevateandthrive\.uk"/);
    assert.match(src, /medsalesintelligencehub\.co\.uk/);
  }
  assert.match(ANDROID, /MSHLiveDeskApp\/android/);
  assert.match(IOS, /MSHLiveDeskApp\/ios/);
});

test('native views hand off PDFs, .ics and blob downloads', () => {
  for (const src of [ANDROID, IOS]) {
    assert.match(src, /application\/pdf/);
    assert.match(src, /text\/calendar/);
    assert.match(src, /MSHAppFile/);   // the blob/data download bridge
  }
});

test('debug probe strip is off in release builds', () => {
  // Android: only a debuggable build shows the probe; the JS "probe" flag is ignored.
  assert.match(ANDROID, /probe = debuggable;/);
  assert.doesNotMatch(ANDROID, /EXTRA_PROBE, false\) \|\|/);
  // iOS: probe only under #if DEBUG.
  assert.match(IOS, /#if DEBUG\s+hub\.probe = true\s+#else\s+hub\.probe = false/);
  const main = read('../src/main.js');
  assert.doesNotMatch(main, /hubSpike/);
});
