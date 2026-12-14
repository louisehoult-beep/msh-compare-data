// Renders the app's own React code + styles.css in headless Chrome with api responses stubbed in the page.
// Usage: WORK=/path/to/dir-with-node_modules node make_screenshots.mjs
import fs from 'node:fs'; import path from 'node:path'; import { fileURLToPath } from 'node:url'; import { execSync } from 'node:child_process';
const here = path.dirname(fileURLToPath(import.meta.url));
const app = path.resolve(here, '..');
const work = process.env.WORK; if (!work) throw new Error('set WORK');
const build = path.join(work, 'build');
fs.rmSync(build, { recursive: true, force: true }); fs.mkdirSync(build, { recursive: true });
fs.cpSync(path.join(app, 'client/src'), path.join(build, 'src'), { recursive: true });           // copy only; app source untouched
let html = fs.readFileSync(path.join(app, 'client/index.html'), 'utf8').replace('<script type="module"', '<script src="/stub.js"></script>\n<script type="module"');
fs.writeFileSync(path.join(build, 'index.html'), html);

// ---- real data ----
const mig = fs.readFileSync(path.resolve(app, '../supabase/migrations/20261026180000_industry_nurses_app.sql'), 'utf8');
const rows = (name) => { const m = mig.match(new RegExp('insert into public\\.' + name + ' \\([^)]*\\) values\\n([\\s\\S]*?);\\n')); return m[1]; };
const parseTuples = (block) => { // SQL tuples -> arrays
  const out = []; let i = 0;
  while (i < block.length) {
    if (block[i] !== '(') { i++; continue; }
    i++; const vals = []; let cur = '', inq = false, tok = false;
    for (; i < block.length; i++) {
      const c = block[i];
      if (inq) { if (c === "'" && block[i + 1] === "'") { cur += "'"; i++; } else if (c === "'") inq = false; else cur += c; continue; }
      if (c === "'") { inq = true; tok = true; cur = ''; continue; }
      if (c === ',' || c === ')') { const v = tok ? cur : cur.trim(); vals.push(tok ? v : v === 'null' ? null : v === 'true' ? true : v === 'false' ? false : isNaN(+v) ? v : +v); cur = ''; tok = false; if (c === ')') { i++; break; } continue; }
      cur += c;
    }
    out.push(vals);
  }
  return out;
};
const today = '2026-11-07';
const events = parseTuples(rows('ain_events')).map((v, i) => ({ id: i + 1, title: v[0], organiser: v[1], detail: v[2], start_date: v[3], end_date: v[4], venue: v[5], source_url: v[6], source_label: v[7], group_label: v[8], members_only: v[9], verified_at: v[10], saved: false }))
  .filter((e) => !e.start_date || (e.end_date || e.start_date) >= today);   // drop events already past on the capture date
const channels = parseTuples(rows('ain_channels')).map((v, i) => ({ id: i + 1, slug: v[0], title: v[1], description: v[2], threads: 0 }));
const jobs = JSON.parse(fs.readFileSync(path.join(here, 'jobs-source.json'), 'utf8')).map((j, i) => ({ id: i + 1, speciality: '', seniority: '', expires_at: null, ...j }));
const ROLES = ["Clinical educator", "Clinical specialist", "Application specialist", "Clinical affairs or regulatory", "Sales or account management", "Training or consultancy", "Moving into industry", "Other"];
const EMPLOYERS = ["Medical device company", "Pharmaceutical company", "Diagnostics company", "Agency or consultancy", "Between roles", "Still in the NHS"];
const member = { id: 'x', name: 'Association Member', email: '', role_category: 'Clinical specialist', employer_type: 'Medical device company', speciality: '', region: '', directory_visible: false, mentoring: 'none', email_notifications: true, status: 'approved', is_admin: false };
fs.writeFileSync(path.join(build, 'stub.js'), `
const D=${JSON.stringify({ events, channels, jobs, ROLES, EMPLOYERS, member })};
const signedIn=location.search.includes('in=1');
const _f=window.fetch;
window.fetch=async(u,o)=>{u=String(u);const j=(x)=>new Response(JSON.stringify(x),{status:200,headers:{'content-type':'application/json'}});
 if(!u.startsWith('/api/'))return _f(u,o);
 if(u.startsWith('/api/me')&&!u.includes('export'))return j({member:signedIn?D.member:null,unread:0});
 if(u.startsWith('/api/events'))return j(D.events);
 if(u.startsWith('/api/jobs'))return j(D.jobs);
 if(u.startsWith('/api/channels'))return j(D.channels);
 if(u.startsWith('/api/options'))return j({roles:D.ROLES,employers:D.EMPLOYERS});
 return j({});};
`);
fs.writeFileSync(path.join(build, 'vite.config.mjs'), `import {defineConfig} from 'vite';import react from '@vitejs/plugin-react';export default defineConfig({root:${JSON.stringify(build)},plugins:[react()],build:{outDir:'dist',emptyOutDir:true},base:'./'});`);
execSync('npx vite build --config ' + path.join(build, 'vite.config.mjs'), { cwd: work, stdio: 'inherit' });
fs.copyFileSync(path.join(build, 'stub.js'), path.join(build, 'dist/stub.js'));
let dh = fs.readFileSync(path.join(build, 'dist/index.html'), 'utf8').replace('src="/stub.js"', 'src="./stub.js"').replace(/<link rel="(manifest|icon|apple-touch-icon)"[^>]*>/g, '');
fs.writeFileSync(path.join(build, 'dist/index.html'), dh);

// ---- capture ----
const { default: puppeteer } = await import(path.join(work, 'node_modules/puppeteer-core/lib/esm/puppeteer/puppeteer-core.js'));
const browser = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: 'new' });
const devices = { ios: { w: 430, h: 932, dir: 'app-store-iphone-6.7' }, android: { w: 360, h: 780, dir: 'google-play-phone' } };
const shots = [
  ['01-welcome', '', null], ['02-events', '?in=1#/events', null], ['03-jobs', '?in=1#/jobs', null],
  ['04-community', '?in=1#/community', 'hideThreads'], ['05-profile-privacy', '?in=1#/me', 'scrollPrivacy'],
];
const server = (await import('node:http')).createServer((q, r) => { const f = path.join(build, 'dist', q.url.split('?')[0] === '/' ? 'index.html' : q.url.split('?')[0]); fs.existsSync(f) ? (r.writeHead(200, { 'content-type': f.endsWith('.js') ? 'text/javascript' : f.endsWith('.css') ? 'text/css' : 'text/html' }), r.end(fs.readFileSync(f))) : (r.writeHead(404), r.end()); }).listen(5199);
for (const [dn, d] of Object.entries(devices)) {
  fs.mkdirSync(path.join(here, d.dir), { recursive: true });
  for (const [name, url, mode] of shots) {
    const page = await browser.newPage();
    await page.setViewport({ width: d.w, height: d.h, deviceScaleFactor: 3, isMobile: true, hasTouch: true });
    await page.goto('http://localhost:5199/' + url, { waitUntil: 'networkidle0' });
    await page.evaluate(() => document.fonts.ready); await new Promise((r) => setTimeout(r, 1200));
    if (mode === 'hideThreads') await page.addStyleTag({ content: '.card .meta { display: none; }' });   // stub has no real thread counts; hide the line rather than show a made-up number
    if (mode === 'scrollPrivacy') await page.evaluate(() => { const el = document.querySelector('input[type=checkbox]'); window.scrollTo(0, el.getBoundingClientRect().top + scrollY - 140); });
    await new Promise((r) => setTimeout(r, 400));
    await page.screenshot({ path: path.join(here, d.dir, name + '.png') });
    await page.close();
  }
}
await browser.close(); server.close();
