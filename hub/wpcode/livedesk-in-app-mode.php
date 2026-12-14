/**
 * Hub phone nav (collapsed INDEX bar) + Live Desk app in-app mode. 02/12/2026.
 * WPCode PHP snippet on medsalesintelligencehub.co.uk (site 254135288), Run Everywhere.
 * Source: hub/wpcode/livedesk-in-app-mode.php in msh-compare-data. Plan step C:
 * Hub/live-desk-app-hub-section-PLAN-2026-11-19.md. WPCode adds the opening php tag itself.
 *
 * PART 1, everyone: at 768px wide or less (and always inside the app) the Hub member bar
 *   (.msh header nav, built by snippet 1331) shows only the INDEX button (from Template Blank)
 *   and the search button. INDEX opens the full page index on tap. CSS only, and only when the
 *   INDEX button exists (:has), so a page without it keeps its full bar.
 * PART 2, Live Desk app only (user agent contains MSHLiveDeskApp/): html class msh-in-app;
 *   no Join, Register, pricing, Subscribe, Shop, Cart, Upgrade, Affiliate, membership options,
 *   Stripe frame or Print; no admin bar; purchase/account pages and the app's own pages
 *   (685, 1174, 687, 167, 166, 165, 4802, 4463, 4504) go to My Hub 4404 (logged in) or /login/;
 *   a logged-in app user on /login/ goes to My Hub; the Hub bar's LOG IN becomes MY HUB; the
 *   marketing header (and its Enter the Live Hub mega menu) is hidden so it cannot cover the
 *   login form.
 *   CookieYes banner (02/12/2026): hidden in the app and answered with CookieYes's own Reject All
 *   (non-essential cookies off, consent recorded by CookieYes); the website keeps the banner.
 * Detection is client side on purpose: logged-out HTML is edge cached for every user agent, so
 * nothing user-agent specific is written into the HTML except the admin bar (logged-in pages
 * are never cached). Plain ASCII.
 */
if ( ! function_exists( 'msh_inapp_is_app' ) ) {
	function msh_inapp_is_app() {
		$ua = isset( $_SERVER['HTTP_USER_AGENT'] ) ? (string) $_SERVER['HTTP_USER_AGENT'] : '';
		return false !== strpos( $ua, 'MSHLiveDeskApp/' );
	}
	add_filter( 'show_admin_bar', function ( $show ) {
		if ( is_user_logged_in() && msh_inapp_is_app() ) {
			return false;
		}
		return $show;
	}, 99 );
	add_action( 'wp_head', 'msh_inapp_head', 1 );
	function msh_inapp_head() {
		if ( is_admin() ) {
			return;
		}
		$li  = is_user_logged_in() ? 'true' : 'false';
		$pid = (int) get_queried_object_id();
		$out = <<<'MSHINAPP'
<style id="msh-phone-nav">
@media (max-width:768px){
.msh header nav:has(> .msh-ix-t){display:flex!important;flex-wrap:nowrap!important;align-items:center!important;justify-content:center!important;gap:8px!important}
.msh header nav:has(> .msh-ix-t) > *:not(.msh-ix-t):not(.mshc-sw){display:none!important}
.msh header nav:has(> .msh-ix-t) > .msh-ix-t{flex:1 1 auto!important;width:auto!important;margin:0!important}
.msh header nav:has(> .msh-ix-t) > .mshc-sw{flex:0 0 auto!important;margin:0!important}
}
html.msh-in-app .msh header nav:has(> .msh-ix-t){display:flex!important;flex-wrap:nowrap!important;align-items:center!important;justify-content:center!important;gap:8px!important}
html.msh-in-app .msh header nav:has(> .msh-ix-t) > *:not(.msh-ix-t):not(.mshc-sw){display:none!important}
html.msh-in-app .msh header nav:has(> .msh-ix-t) > .msh-ix-t{flex:1 1 auto!important;width:auto!important;margin:0!important}
html.msh-in-app .msh header nav:has(> .msh-ix-t) > .mshc-sw{flex:0 0 auto!important;margin:0!important}
html.msh-in-app{margin-top:0!important}
html.msh-in-app #wpadminbar{display:none!important}
html.msh-in-app .msh-hdr{display:none!important}
html.msh-in-app iframe[src*="stripe"]{display:none!important}
html.msh-in-app .cky-consent-container,html.msh-in-app .cky-overlay,html.msh-in-app .cky-modal,html.msh-in-app .cky-btn-revisit-wrapper{display:none!important}
html.msh-in-app a[href*="join-the-hub"],html.msh-in-app a[href*="/register"],html.msh-in-app a[href*="/checkout"],html.msh-in-app a[href*="/cart"],html.msh-in-app a[href*="/shop"],html.msh-in-app a[href*="affiliate"],html.msh-in-app a[href*="association-for-industry-professional-nurses"],html.msh-in-app a[href*="/my-account"],html.msh-in-app a[href*="/account/"],html.msh-in-app a[href*="buy.stripe"],html.msh-in-app a[href*="membership-options"],html.msh-in-app a[href*="pricing"],html.msh-in-app a[href*="subscribe"],html.msh-in-app a[href*="upgrade"],html.msh-in-app .msh-inapp-hide{display:none!important}
</style>
<script id="msh-in-app-mode">
(function(){
var UA=navigator.userAgent||'';var D=document.documentElement;
if(UA.indexOf('MSHLiveDeskApp/')===-1){D.classList.remove('msh-in-app');window.MSH_IN_APP=false;return;}
window.MSH_IN_APP=true;D.classList.add('msh-in-app');
var LI=__LI__;var PID=__PID__;
var MYHUB='/medical-sales-hub/my-hub/';var DEST=LI?MYHUB:'/login/';
var IDS=[685,1174,687,167,166,165,4802,4463,4504];
var PATHS=/^\/(register|join|join-the-hub|account|my-account|checkout|cart|shop|subscribe|pricing|affiliate-registration|affiliate-area|membership-options|medical-sales-hub\/live-desk-app|medical-sales-hub\/phone-alerts|medical-sales-hub\/app)(\/|$)/i;
var P=location.pathname;
var go=IDS.indexOf(PID)!==-1||PATHS.test(P);
if(LI){if(/^\/login(\/|$)/i.test(P)){go=true;}}
if(go){if(P!==DEST){location.replace(DEST);return;}}
var HREF=/(join-the-hub|\/register|\/join(\/|\?|#|$)|pricing|checkout|\/cart|\/shop|subscribe|upgrade|membership-options|\/my-account|\/account\/|buy\.stripe|affiliate|association-for-industry-professional-nurses)/i;
var TEXT=/^(join|join now|join the hub|join today|become a member|subscribe|subscribe now|pricing|see pricing|prices|plans and pricing|upgrade|upgrade now|upgrade your plan|shop|cart|basket|checkout|buy now|see membership options|membership options|start (your )?(free )?trial|affiliate|affiliate programme|affiliates|register|register free|nhs clinician\? register free)\W*$/i;
var PRINT=/^\s*(print|print this page|print page|print \/ save as pdf|print or save)\b/i;
function sweep(){
var b=document.body;if(!b){return;}
b.classList.add('msh-in-app');
cky();
var f=document.querySelectorAll('iframe[src*="stripe"]');for(var i=0;i<f.length;i++){f[i].parentNode.removeChild(f[i]);}
var a=document.querySelectorAll('a,button,input[type=button],input[type=submit]');
for(var j=0;j<a.length;j++){var e=a[j];if(e.classList.contains('msh-inapp-hide')){continue;}
if(e.closest('#wpadminbar')){continue;}
var h=e.getAttribute('href')||'';var t=(e.innerText||e.value||e.getAttribute('aria-label')||'').replace(/\s+/g,' ').trim();
var oc=e.getAttribute('onclick')||'';
var hit=false;
if(h){if(HREF.test(h)){hit=true;}}
if(!hit){if(t.length<60){if(TEXT.test(t)){hit=true;}}}
if(!hit){if(PRINT.test(t)){hit=true;}}
if(!hit){if(oc.indexOf('print(')!==-1){hit=true;}}
if(hit){
e.classList.add('msh-inapp-hide');
var li=e.parentNode;if(li){if(li.tagName==='LI'){if(li.children.length===1){li.classList.add('msh-inapp-hide');}}}
}}
if(LI){var L=document.querySelectorAll('.msh header nav a[href="/login/"]');for(var k=0;k<L.length;k++){L[k].setAttribute('href',MYHUB);L[k].textContent='MY HUB';}}
}
var ckyDone=false;
function cky(){if(ckyDone){return;}if(/(?:^|;\s*)cookieyes-consent=[^;]*action(?:%3A|:)yes/i.test(document.cookie)){ckyDone=true;return;}
var r=document.querySelector('.cky-consent-container .cky-btn-reject')||document.querySelector('[data-cky-tag="reject-button"]');if(r){ckyDone=true;r.click();}}
var q=0;function soon(){if(q){return;}q=setTimeout(function(){q=0;sweep();},120);}
document.addEventListener('click',function(ev){var t=ev.target;var a=t?t.closest('a[href]'):null;if(!a){return;}var h=a.getAttribute('href')||'';
var u;try{u=new URL(h,location.href);}catch(x){return;}
if(u.host!==location.host){return;}
if(PATHS.test(u.pathname)){ev.preventDefault();ev.stopPropagation();location.href=DEST;}
},true);
function start(){sweep();try{new MutationObserver(soon).observe(document.body,{childList:true,subtree:true});}catch(x){}
window.addEventListener('load',function(){sweep();setTimeout(sweep,1500);setTimeout(sweep,4000);});}
if(document.readyState==='loading'){document.addEventListener('DOMContentLoaded',start);}else{start();}
})();
</script>
MSHINAPP;
		echo str_replace( array( '__LI__', '__PID__' ), array( $li, (string) $pid ), $out );
	}
}
