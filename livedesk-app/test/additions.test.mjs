import test from 'node:test';
import assert from 'node:assert/strict';
import { isStale, matchesQuery, narrowFeed, searchCareers, toggleSaved, isSaved, savedKey, SAVED_MAX } from '../src/logic.js';

const NOW = Date.parse('2026-12-07T12:00:00Z');

test('isStale: fresh, old, unreadable', () => {
  assert.equal(isStale('2026-12-07T11:00:00Z', NOW), false);
  assert.equal(isStale('2026-12-07T08:30:00Z', NOW), true);
  assert.equal(isStale('2026-11-16T10:11:10Z', NOW), true);
  assert.equal(isStale('', NOW), false);
  assert.equal(isStale(undefined, NOW), false);
});

test('matchesQuery: every word, any order, case and accents ignored', () => {
  assert.ok(matchesQuery('Class 4 Medicines Defect Notification', 'defect class'));
  assert.ok(matchesQuery('Café recall', 'cafe'));
  assert.ok(matchesQuery('anything', '   '));
  assert.ok(!matchesQuery('NICE guidance', 'nice recall'));
});

const panels = [
  { title: 'MHRA ALERTS', rows: [
    { kind: 'note', title: 'Checked 10:00' },
    { kind: 'item', title: 'Infusion pump recall', url: 'https://a', new: true },
    { kind: 'item', title: 'Field Safety Notice', summary: 'Catheter batch withdrawn', url: 'https://b' },
  ] },
  { title: 'NICE GUIDANCE', rows: [{ kind: 'item', title: 'HTG786 melphalan', url: 'https://c' }] },
  { title: 'SUPPLY', rows: [{ kind: 'story', title: 'Shortage: 2 linked notices', members: [{ title: 'Catheter shortage', url: 'https://d' }], url: '' }] },
];

test('narrowFeed: no narrowing returns the same panels', () => {
  assert.equal(narrowFeed(panels, {}), panels);
});

test('narrowFeed: search reaches summaries and story members, drops notes and empty panels', () => {
  const out = narrowFeed(panels, { q: 'catheter' });
  assert.deepEqual(out.map((p) => p.title), ['MHRA ALERTS', 'SUPPLY']);
  assert.deepEqual(out[0].rows.map((r) => r.url), ['https://b']);
});

test('narrowFeed: search matches the desk name too', () => {
  assert.deepEqual(narrowFeed(panels, { q: 'nice' }).map((p) => p.title), ['NICE GUIDANCE']);
});

test('narrowFeed: new only', () => {
  const out = narrowFeed(panels, { onlyNew: true });
  assert.equal(out.length, 1);
  assert.equal(out[0].rows[0].title, 'Infusion pump recall');
});

test('searchCareers: title, company, location', () => {
  const roles = [
    { title: 'Territory Manager', company: 'Abbott', location: 'Leeds', kind: 'Territory and account manager' },
    { title: 'Clinical Specialist', company: 'Stryker', location: 'Bristol', kind: '' },
  ];
  assert.equal(searchCareers(roles, 'stryker').length, 1);
  assert.equal(searchCareers(roles, 'leeds territory').length, 1);
  assert.equal(searchCareers(roles, '').length, 2);
  assert.equal(searchCareers(null, 'x').length, 0);
});

test('toggleSaved: add newest first, remove on second tap, keeps desk and badge', () => {
  const row = { title: 'Pump recall', url: 'https://a', date: '2026-12-01', badge: 'Act by 9 Dec' };
  let s = toggleSaved([], row, 'MHRA ALERTS', NOW);
  assert.equal(s.length, 1);
  assert.deepEqual(s[0], { title: 'Pump recall', url: 'https://a', date: '2026-12-01', desk: 'MHRA ALERTS', savedAt: NOW, badge: 'Act by 9 Dec' });
  assert.ok(isSaved(s, row));
  s = toggleSaved(s, { title: 'Other', url: 'https://b' }, '', NOW);
  assert.equal(s[0].url, 'https://b');
  s = toggleSaved(s, row);
  assert.equal(s.length, 1);
  assert.ok(!isSaved(s, row));
});

test('toggleSaved: ignores rows with no link or title, caps the list, survives bad input', () => {
  assert.deepEqual(toggleSaved([], {}), []);
  assert.equal(savedKey(null), '');
  let s = null;
  for (let i = 0; i < SAVED_MAX + 5; i++) s = toggleSaved(s, { title: 't' + i, url: 'https://x/' + i });
  assert.equal(s.length, SAVED_MAX);
  assert.equal(s[0].url, 'https://x/' + (SAVED_MAX + 4));
});
