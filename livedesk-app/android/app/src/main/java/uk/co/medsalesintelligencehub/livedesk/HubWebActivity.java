package uk.co.medsalesintelligencehub.livedesk;

import android.annotation.SuppressLint;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.Message;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.activity.OnBackPressedCallback;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

import androidx.core.content.FileProvider;

import org.json.JSONArray;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * The Hub inside the Live Desk app (spike 19/11/2026, release 1.2.0).
 * - One WebView, the app's persistent CookieManager store: a Hub login stays.
 * - User agent ends with "MSHLiveDeskApp/android" (the Hub's in-app mode keys on it).
 * - Hub links stay here; other sites, target=_blank and window.open go to the
 *   phone's browser; mailto:/tel: go to their apps.
 * - PDFs go to the share sheet; .ics files become Add to calendar; blob: and
 *   data: downloads made by the Hub's own scripts come through the MSHAppFile
 *   bridge (FILE_JS) and are handled the same way.
 * - Probe (debuggable builds only, never in a release build): logs MSH_GATE and
 *   data-gate-reads under the tag "MSHHubProbe" and shows them in a strip.
 */
public class HubWebActivity extends AppCompatActivity {
    public static final String HUB_HOST = "medsalesintelligencehub.co.uk";
    public static final String LOGIN_URL = "https://" + HUB_HOST + "/login/";
    public static final String EXTRA_URL = "url";
    public static final String EXTRA_PROBE = "probe";
    public static final String UA_TOKEN = "MSHLiveDeskApp/android";
    static final String TAG = "MSHHubProbe";

    static final String REMEMBER_JS =
        "(function(){document.querySelectorAll('input[name=rememberme],input[name=pms_login_remember],input[type=checkbox][id*=remember]')"
        + ".forEach(function(c){c.checked=true;});})();";
    static final String PROBE_JS =
        "(function(){var g=window.MSH_GATE,b=document.body;return JSON.stringify({url:location.href,title:document.title,"
        + "ua:navigator.userAgent,gate:!!(g&&g.nonce),gateRoot:g&&g.root||null,reads:document.documentElement.getAttribute('data-gate-reads'),"
        + "loggedIn:!!(b&&b.classList.contains('logged-in'))});})()";

    // Blob/data downloads (the Hub's "Add to my calendar" builds the .ics in the page):
    // read the file in the page and hand it to MSHAppFile.save(name, mime, base64).
    static final String FILE_JS =
        "(function(){if(window.__mshFile)return;window.__mshFile=1;"
        + "function grab(a){var h=a&&a.href||'';if(!/^(blob|data):/i.test(h))return false;var n=a.getAttribute('download')||'file';"
        + "fetch(h).then(function(r){return r.blob();}).then(function(b){var fr=new FileReader();fr.onload=function(){var s=String(fr.result);"
        + "MSHAppFile.save(n,b.type||'',s.slice(s.indexOf(',')+1));};fr.readAsDataURL(b);});return true;}"
        + "var oc=HTMLAnchorElement.prototype.click;HTMLAnchorElement.prototype.click=function(){if(grab(this))return;return oc.apply(this,arguments);};"
        + "document.addEventListener('click',function(e){var a=e.target&&e.target.closest&&e.target.closest('a[href]');"
        + "if(a&&grab(a)){e.preventDefault();e.stopPropagation();}},true);})();";

    static final String PDF = "application/pdf";
    static final String ICS = "text/calendar";

    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private WebView web;
    private TextView probeView;
    private boolean probe;
    private final Handler handler = new Handler(Looper.getMainLooper());

    static boolean isHub(Uri u) {
        if (u == null || u.getHost() == null) return false;
        String s = u.getScheme();
        if (!"https".equals(s) && !"http".equals(s)) return false;
        String h = u.getHost().toLowerCase();
        return h.equals(HUB_HOST) || h.equals("www." + HUB_HOST);
    }

    // Hub login (msh-login/v1/verify) sends the browser through the shared sign-in bridge
    // on elevateandthrive.uk, which then returns to the Hub page in redirect_to.
    // That one path must stay in the app, or the post-login page opens in the phone's browser.
    static final String BRIDGE_HOST = "elevateandthrive.uk";
    static final String BRIDGE_PATH = "/sso-bridge";

    static boolean isLoginBridge(Uri u) {
        if (u == null || u.getHost() == null || !"https".equals(u.getScheme())) return false;
        String h = u.getHost().toLowerCase();
        String p = u.getPath() == null ? "" : u.getPath();
        return (h.equals(BRIDGE_HOST) || h.equals("www." + BRIDGE_HOST)) && p.startsWith(BRIDGE_PATH);
    }

    static boolean staysInside(Uri u) {
        return isHub(u) || isLoginBridge(u);
    }

    // Never write a sign-in token to the log.
    static String forLog(Uri u) {
        return String.valueOf(u).replaceAll("(msh_token=)[^&]*", "$1***");
    }

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        boolean debuggable = (getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0;
        probe = debuggable;
        if (debuggable) WebView.setWebContentsDebuggingEnabled(true);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#0B1C33"));

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(8), dp(4), dp(8), dp(4));
        Button close = new Button(this);
        close.setText("Done");
        close.setOnClickListener(v -> finish());
        Button back = new Button(this);
        back.setText("Back");
        back.setOnClickListener(v -> { if (web.canGoBack()) web.goBack(); });
        TextView title = new TextView(this);
        title.setText("The Hub");
        title.setTextColor(Color.parseColor("#E0BE8E"));
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        title.setPadding(dp(12), 0, 0, 0);
        bar.addView(close);
        bar.addView(back);
        bar.addView(title);
        root.addView(bar);

        web = new WebView(this);
        root.addView(web, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        probeView = new TextView(this);
        probeView.setTextColor(Color.WHITE);
        probeView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11);
        probeView.setPadding(dp(8), dp(4), dp(8), dp(4));
        probeView.setBackgroundColor(Color.parseColor("#132238"));
        if (probe) root.addView(probeView);
        setContentView(root);
        ViewCompat.setOnApplyWindowInsetsListener(root, (v, insets) -> {
            Insets b = insets.getInsets(WindowInsetsCompat.Type.systemBars());
            v.setPadding(b.left, b.top, b.right, b.bottom);
            return insets;
        });

        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        cm.setAcceptThirdPartyCookies(web, true);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setSupportMultipleWindows(true);
        s.setJavaScriptCanOpenWindowsAutomatically(true);
        s.setUserAgentString(s.getUserAgentString() + " " + UA_TOKEN);
        web.addJavascriptInterface(new FileBridge(), "MSHAppFile");
        web.setDownloadListener((url, ua, disposition, mime, length) -> download(url, ua, disposition, mime));

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                if (!req.isForMainFrame()) return false;
                Uri u = req.getUrl();
                String path = u.getPath() == null ? "" : u.getPath().toLowerCase();
                if (isHub(u) && (path.endsWith(".pdf") || path.endsWith(".ics"))) {
                    download(u.toString(), null, null, path.endsWith(".pdf") ? PDF : ICS);
                    return true;
                }
                if (staysInside(u)) return false;
                String sc = u.getScheme() == null ? "" : u.getScheme();
                if (sc.equals("about") || sc.equals("data") || sc.equals("blob")) return false;
                openOutside(u);
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                view.evaluateJavascript(FILE_JS, null);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                view.evaluateJavascript(FILE_JS, null);
                view.evaluateJavascript(REMEMBER_JS, null);
                CookieManager.getInstance().flush();
                if (probe) {
                    runProbe("load");
                    handler.postDelayed(() -> runProbe("6s"), 6000);
                    handler.postDelayed(() -> runProbe("15s"), 15000);
                }
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            // target=_blank and window.open: hand the address to the phone's browser.
            @Override
            public boolean onCreateWindow(WebView view, boolean isDialog, boolean isUserGesture, Message resultMsg) {
                WebView temp = new WebView(HubWebActivity.this);
                temp.setWebViewClient(new WebViewClient() {
                    @Override
                    public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                        openOutside(req.getUrl());
                        v.destroy();
                        return true;
                    }
                });
                ((WebView.WebViewTransport) resultMsg.obj).setWebView(temp);
                resultMsg.sendToTarget();
                return true;
            }
        });

        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (web.canGoBack()) web.goBack(); else finish();
            }
        });

        String url = getIntent().getStringExtra(EXTRA_URL);
        web.loadUrl(url != null && isHub(Uri.parse(url)) ? url : LOGIN_URL);
    }

    private void runProbe(String when) {
        if (web == null) return;
        web.evaluateJavascript(PROBE_JS, result -> {
            String json = result;
            try { json = new JSONArray("[" + result + "]").getString(0); } catch (Exception ignored) { }
            Log.i(TAG, when + " " + json);
            probeView.setText("probe " + when + ": " + json);
        });
    }

    // ---- files: PDFs to the share sheet, .ics to Add to calendar

    /** Called from the page for blob: and data: downloads. */
    final class FileBridge {
        @JavascriptInterface
        public void save(String name, String mime, String base64) {
            try {
                byte[] bytes = android.util.Base64.decode(base64, android.util.Base64.DEFAULT);
                File f = writeCache(name, bytes);
                runOnUiThread(() -> handOff(f, mime));
            } catch (Exception e) {
                Log.w(TAG, "file bridge failed", e);
            }
        }
    }

    /** A Hub file behind the login: fetch it with the view's cookies, then hand it off. */
    private void download(String url, String ua, String disposition, String mime) {
        Uri u = Uri.parse(url);
        if (!isHub(u)) { openOutside(u); return; }
        final String name = URLUtil.guessFileName(url, disposition, mime);
        final String agent = ua != null ? ua : web.getSettings().getUserAgentString();
        io.execute(() -> {
            HttpURLConnection c = null;
            try {
                c = (HttpURLConnection) new URL(url).openConnection();
                c.setRequestProperty("User-Agent", agent);
                String cookies = CookieManager.getInstance().getCookie(url);
                if (cookies != null) c.setRequestProperty("Cookie", cookies);
                c.setInstanceFollowRedirects(true);
                String type = c.getContentType() != null ? c.getContentType() : (mime == null ? "" : mime);
                File f;
                try (InputStream in = c.getInputStream()) { f = writeCache(name, readAll(in)); }
                final String t = type;
                runOnUiThread(() -> handOff(f, t));
            } catch (Exception e) {
                Log.w(TAG, "download failed " + forLog(u), e);
            } finally {
                if (c != null) c.disconnect();
            }
        });
    }

    static byte[] readAll(InputStream in) throws java.io.IOException {
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] buf = new byte[16384];
        int n;
        while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
        return out.toByteArray();
    }

    private File writeCache(String name, byte[] bytes) throws Exception {
        File dir = new File(getCacheDir(), "hub-files");
        if (!dir.exists() && !dir.mkdirs()) throw new Exception("no cache dir");
        String safe = (name == null || name.isEmpty() ? "file" : name).replaceAll("[^A-Za-z0-9._-]", "_");
        File f = new File(dir, safe);
        try (OutputStream out = new FileOutputStream(f)) { out.write(bytes); }
        return f;
    }

    private void handOff(File f, String mime) {
        String m = mime == null ? "" : mime.toLowerCase();
        String n = f.getName().toLowerCase();
        Uri uri = FileProvider.getUriForFile(this, getPackageName() + ".fileprovider", f);
        if (m.contains("calendar") || n.endsWith(".ics")) { addToCalendar(f, uri); return; }
        String type = m.contains("pdf") || n.endsWith(".pdf") ? PDF : (m.isEmpty() ? "application/octet-stream" : m.split(";")[0]);
        Intent send = new Intent(Intent.ACTION_SEND).setType(type).putExtra(Intent.EXTRA_STREAM, uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        startActivity(Intent.createChooser(send, null));
    }

    /** One event: the calendar app's own Add event screen. Several: the phone's .ics handler, else share. */
    private void addToCalendar(File f, Uri uri) {
        java.util.List<IcsEvent> events;
        try (InputStream in = new java.io.FileInputStream(f)) { events = IcsEvent.parse(new String(readAll(in), "UTF-8")); }
        catch (Exception e) { events = new java.util.ArrayList<>(); }
        if (events.size() == 1) {
            try { startActivity(events.get(0).insertIntent()); return; }
            catch (ActivityNotFoundException ignored) { }
        }
        Intent view = new Intent(Intent.ACTION_VIEW).setDataAndType(uri, ICS).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        if (view.resolveActivity(getPackageManager()) != null) {
            startActivity(Intent.createChooser(view, "Add to calendar"));
            return;
        }
        Intent send = new Intent(Intent.ACTION_SEND).setType(ICS).putExtra(Intent.EXTRA_STREAM, uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        startActivity(Intent.createChooser(send, "Add to calendar"));
    }

    private void openOutside(Uri u) {
        Log.i(TAG, "outside " + forLog(u));
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, u).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (ActivityNotFoundException e) {
            Log.w(TAG, "no app for " + forLog(u));
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        io.shutdown();
        HubViewPlugin.hubClosed();
        if (web != null) web.destroy();
        super.onDestroy();
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
