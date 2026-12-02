package uk.co.medsalesintelligencehub.livedesk;

import android.content.Intent;
import android.webkit.CookieManager;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import java.lang.ref.WeakReference;

/**
 * The Hub web view. JS: registerPlugin('HubView').
 *   open({ url })   shows a Hub page in HubWebActivity
 *   status()        { loggedIn } from the web view's Hub login cookie
 *   signOut()       clears the web view cookies (the Hub login)
 *   event "closed"  the Hub view was closed (the tab re-reads status)
 */
@CapacitorPlugin(name = "HubView")
public class HubViewPlugin extends Plugin {
    private static WeakReference<HubViewPlugin> current = new WeakReference<>(null);

    @Override
    public void load() {
        current = new WeakReference<>(this);
    }

    static void hubClosed() {
        HubViewPlugin p = current.get();
        if (p != null) p.notifyListeners("closed", new JSObject());
    }

    static boolean loggedIn() {
        String c = CookieManager.getInstance().getCookie("https://" + HubWebActivity.HUB_HOST + "/");
        return c != null && c.contains("wordpress_logged_in_");
    }

    @PluginMethod
    public void open(PluginCall call) {
        String url = call.getString("url", HubWebActivity.LOGIN_URL);
        Intent i = new Intent(getContext(), HubWebActivity.class);
        i.putExtra(HubWebActivity.EXTRA_URL, url);
        getActivity().startActivity(i);
        call.resolve();
    }

    @PluginMethod
    public void status(PluginCall call) {
        JSObject r = new JSObject();
        r.put("loggedIn", loggedIn());
        call.resolve(r);
    }

    @PluginMethod
    public void signOut(PluginCall call) {
        CookieManager cm = CookieManager.getInstance();
        cm.removeAllCookies(done -> { cm.flush(); call.resolve(); });
    }
}
