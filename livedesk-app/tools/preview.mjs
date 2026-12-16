// Local browser preview of the app's web layer, for review screenshots at phone width
// when no Xcode/Android SDK is to hand. Never shipped: writes preview-out/ (gitignored).
//
//   npm run build
//   node tools/preview.mjs <feed.json> [careers.json]   then serve preview-out/ on any port
//
// The page answers the app's own server calls from the fixture files, so nothing
// touches the live Supabase project (no guest accounts made, no devices registered).
// Query string picks the state: ?state=member (default) | access | offline.
import { cpSync, mkdirSync, readFileSync, writeFileSync, rmSync } from 'node:fs';

const [feedPath, careersPath] = process.argv.slice(2);
if (!feedPath) { console.error('usage: node tools/preview.mjs <feed.json> [careers.json]'); process.exit(2); }
const out = new URL('../preview-out/', import.meta.url);
rmSync(out, { recursive: true, force: true }); mkdirSync(out);
cpSync(new URL('../www/', import.meta.url), out, { recursive: true });
const feed = JSON.parse(readFileSync(feedPath, 'utf8'));
const careers = careersPath ? JSON.parse(readFileSync(careersPath, 'utf8')) : null;
const cfg = JSON.parse(readFileSync(new URL('../../alerts/config.json', import.meta.url), 'utf8'));
const ref = new URL(cfg.supabaseUrl).hostname.split('.')[0];

writeFileSync(new URL('preview.js', out), `(function(){
var FEED=${JSON.stringify(feed)}, CAREERS=${JSON.stringify(careers)};
var state=(new URLSearchParams(location.search).get('state'))||'member';
var user={id:'00000000-0000-4000-8000-000000000001',aud:'authenticated',role:'authenticated',email:'preview@example.com',is_anonymous:false,email_confirmed_at:'2026-01-01T00:00:00Z',app_metadata:{},user_metadata:{}};
var tok='eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJwcmV2aWV3In0.preview';
var session={access_token:tok,refresh_token:'preview',token_type:'bearer',expires_in:3600*24*365,expires_at:Math.floor(Date.now()/1000)+3600*24*365,user:user};
localStorage.setItem('CapacitorStorage.sb-${ref}-auth-token',JSON.stringify(session));
var json=function(code,body){return Promise.resolve(new Response(JSON.stringify(body),{status:code,headers:{'Content-Type':'application/json'}}));};
var real=window.fetch.bind(window);
window.fetch=function(url,opt){
  url=String(url&&url.url||url);
  if(url.indexOf('${cfg.supabaseUrl}')!==0) return real(url,opt);
  if(state==='offline') return Promise.reject(new TypeError('offline'));
  if(url.indexOf('/auth/v1/user')>0) return json(200,user);
  if(url.indexOf('/auth/v1/')>0) return json(200,session);
  var a={}; try{a=JSON.parse(opt&&opt.body||'{}');}catch(e){}
  var st=state==='access'?{ok:true,access:false}:{ok:true,access:true,via:'hub',hub_until:'2027-01-05'};
  if(a.action==='status') return json(200,st);
  if(a.action==='feed') return state==='access'?json(402,st):json(200,Object.assign({feed:FEED},st));
  if(a.action==='careers') return CAREERS?json(200,Object.assign({careers:CAREERS},st)):json(404,{ok:false});
  return json(200,{ok:true});
};
})();`);
const html = readFileSync(new URL('index.html', out), 'utf8')
  .replace(/<meta http-equiv="Content-Security-Policy"[^>]*>/, '')
  .replace('<script type="module" src="app.js">', '<script src="preview.js"></script>\n  <script type="module" src="app.js">');
writeFileSync(new URL('index.html', out), html);
console.log('preview-out/ written: serve it and open /?state=member|access|offline');
