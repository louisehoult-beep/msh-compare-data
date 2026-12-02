import UIKit
import WebKit
import Capacitor
import QuickLook
import EventKit
import EventKitUI

// The Hub inside the Live Desk app (spike 19/11/2026, release 1.2.0).
// - WKWebView on the default (persistent) website data store: a Hub login stays.
// - User agent ends with "MSHLiveDeskApp/ios" (the Hub's in-app mode keys on it).
// - Hub links stay here; other sites, target=_blank and window.open go to the
//   phone's browser; mailto:/tel: go to their apps.
// - PDFs go to the share sheet; .ics files become Add to calendar; blob: and
//   data: downloads made by the Hub's own scripts come through the MSHAppFile
//   message handler (fileJS) and are handled the same way.
// - Probe (DEBUG builds only, never in a release build): logs MSH_GATE and
//   data-gate-reads as "MSHHubProbe ..." and shows them in a strip at the bottom.

enum Hub {
    static let host = "medsalesintelligencehub.co.uk"
    static let loginURL = URL(string: "https://\(host)/login/")!
    static let uaToken = "MSHLiveDeskApp/ios"

    static func isHub(_ url: URL?) -> Bool {
        guard let u = url, let scheme = u.scheme?.lowercased(), scheme == "https" || scheme == "http",
              let h = u.host?.lowercased() else { return false }
        return h == host || h == "www." + host
    }

    // Hub login (msh-login/v1/verify) sends the browser through the shared sign-in bridge
    // on elevateandthrive.uk, which then returns to the Hub page in redirect_to.
    // That one path must stay in the app, or the post-login page opens in the phone's browser.
    static let bridgeHost = "elevateandthrive.uk"
    static let bridgePath = "/sso-bridge"

    static func isLoginBridge(_ url: URL?) -> Bool {
        guard let u = url, u.scheme?.lowercased() == "https", let h = u.host?.lowercased() else { return false }
        return (h == bridgeHost || h == "www." + bridgeHost) && u.path.hasPrefix(bridgePath)
    }

    static func staysInside(_ url: URL?) -> Bool { isHub(url) || isLoginBridge(url) }

    static let pdf = "application/pdf"
    static let ics = "text/calendar"

    /// The Hub login cookie in the view's (persistent, default) store.
    static func loggedIn(_ done: @escaping (Bool) -> Void) {
        WKWebsiteDataStore.default().httpCookieStore.getAllCookies { cookies in
            let now = Date()
            done(cookies.contains { c in
                c.name.hasPrefix("wordpress_logged_in_") && c.domain.lowercased().contains(host)
                    && (c.expiresDate.map { $0 > now } ?? true)
            })
        }
    }

    // Never write a sign-in token to the log.
    static func forLog(_ url: URL) -> String {
        url.absoluteString.replacingOccurrences(of: "(msh_token=)[^&]*", with: "$1***", options: .regularExpression)
    }
}

class MainViewController: CAPBridgeViewController {
    override open func capacitorDidLoad() {
        bridge?.registerPluginInstance(HubViewPlugin())
    }

    // Test builds only: `simctl launch ... -hubUrl <url>` opens the Hub view straight away.
    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        #if DEBUG
        if let s = UserDefaults.standard.string(forKey: "hubUrl"), let u = URL(string: s), presentedViewController == nil {
            UserDefaults.standard.removeObject(forKey: "hubUrl")
            HubWebViewController.present(from: self, url: u, probe: true)
        }
        #endif
    }
}

@objc(HubViewPlugin)
public class HubViewPlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "HubViewPlugin"
    public let jsName = "HubView"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "open", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "status", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "signOut", returnType: CAPPluginReturnPromise),
    ]

    static weak var current: HubViewPlugin?
    override public func load() { HubViewPlugin.current = self }
    static func hubClosed() { current?.notifyListeners("closed", data: [:]) }

    @objc func status(_ call: CAPPluginCall) {
        Hub.loggedIn { yes in call.resolve(["loggedIn": yes]) }
    }

    @objc func open(_ call: CAPPluginCall) {
        let url = call.getString("url").flatMap(URL.init(string:)) ?? Hub.loginURL
        DispatchQueue.main.async {
            guard let vc = self.bridge?.viewController else { call.reject("no view"); return }
            HubWebViewController.present(from: vc, url: url, probe: false)
            call.resolve()
        }
    }

    @objc func signOut(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            let store = WKWebsiteDataStore.default()
            store.fetchDataRecords(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes()) { records in
                let hub = records.filter {
                    let n = $0.displayName.lowercased()
                    return n.contains(Hub.host) || n.contains(Hub.bridgeHost)
                }
                store.removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), for: hub) { call.resolve() }
            }
        }
    }
}

/// Avoids a retain cycle between the content controller and the view controller.
final class WeakMessageHandler: NSObject, WKScriptMessageHandler {
    weak var target: WKScriptMessageHandler?
    init(_ target: WKScriptMessageHandler) { self.target = target }
    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) {
        target?.userContentController(c, didReceive: m)
    }
}

final class HubWebViewController: UIViewController, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler,
                                  QLPreviewControllerDataSource, EKEventEditViewDelegate {
    private var web: WKWebView!
    private let probeLabel = UILabel()
    private var startURL: URL = Hub.loginURL
    private var probe = false

    static let rememberJS = """
    (function(){var f=function(){document.querySelectorAll('input[name=rememberme],input[name=pms_login_remember],input[type=checkbox][id*=remember]').forEach(function(c){c.checked=true;});};f();setTimeout(f,800);})();
    """
    // Blob/data downloads (the Hub's "Add to my calendar" builds the .ics in the page).
    static let fileJS = """
    (function(){if(window.__mshFile)return;window.__mshFile=1;function post(n,m,d){window.webkit.messageHandlers.MSHAppFile.postMessage({name:n,mime:m,data:d});}function grab(a){var h=a&&a.href||'';if(!/^(blob|data):/i.test(h))return false;var n=a.getAttribute('download')||'file';fetch(h).then(function(r){return r.blob();}).then(function(b){var fr=new FileReader();fr.onload=function(){var s=String(fr.result);post(n,b.type||'',s.slice(s.indexOf(',')+1));};fr.readAsDataURL(b);});return true;}var oc=HTMLAnchorElement.prototype.click;HTMLAnchorElement.prototype.click=function(){if(grab(this))return;return oc.apply(this,arguments);};document.addEventListener('click',function(e){var a=e.target&&e.target.closest&&e.target.closest('a[href]');if(a&&grab(a)){e.preventDefault();e.stopPropagation();}},true);})();
    """
    private var previewURL: URL?

    static let probeJS = """
    (function(){var g=window.MSH_GATE,b=document.body;return JSON.stringify({url:location.href,title:document.title,ua:navigator.userAgent,gate:!!(g&&g.nonce),gateRoot:g&&g.root||null,reads:document.documentElement.getAttribute('data-gate-reads'),loggedIn:!!(b&&b.classList.contains('logged-in'))});})()
    """

    static func present(from vc: UIViewController, url: URL, probe: Bool) {
        let hub = HubWebViewController()
        hub.startURL = Hub.isHub(url) ? url : Hub.loginURL
        #if DEBUG
        hub.probe = true
        #else
        hub.probe = false
        #endif
        let nav = UINavigationController(rootViewController: hub)
        nav.modalPresentationStyle = .fullScreen
        // Navy bar, white title and buttons (navy means white text)
        let bar = UINavigationBarAppearance()
        bar.configureWithOpaqueBackground()
        bar.backgroundColor = UIColor(red: 0.043, green: 0.11, blue: 0.2, alpha: 1)
        bar.titleTextAttributes = [.foregroundColor: UIColor.white]
        nav.navigationBar.standardAppearance = bar
        nav.navigationBar.scrollEdgeAppearance = bar
        nav.navigationBar.compactAppearance = bar
        nav.navigationBar.tintColor = .white
        vc.present(nav, animated: true)
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "The Hub"
        view.backgroundColor = UIColor(red: 0.043, green: 0.11, blue: 0.2, alpha: 1)
        navigationItem.leftBarButtonItem = UIBarButtonItem(title: "Done", style: .plain, target: self, action: #selector(done))
        navigationItem.rightBarButtonItem = UIBarButtonItem(title: "Back", style: .plain, target: self, action: #selector(back))

        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        config.applicationNameForUserAgent = "Mobile/15E148 " + Hub.uaToken
        config.userContentController.addUserScript(
            WKUserScript(source: Self.rememberJS, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        config.userContentController.addUserScript(
            WKUserScript(source: Self.fileJS, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        config.userContentController.add(WeakMessageHandler(self), name: "MSHAppFile")
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        #if DEBUG
        if #available(iOS 16.4, *) { web.isInspectable = true }
        #endif

        let stack = UIStackView(arrangedSubviews: [web])
        stack.axis = .vertical
        if probe {
            probeLabel.numberOfLines = 3
            probeLabel.font = .monospacedSystemFont(ofSize: 10, weight: .regular)
            probeLabel.textColor = .white
            probeLabel.backgroundColor = UIColor(red: 0.075, green: 0.133, blue: 0.22, alpha: 1)
            probeLabel.text = "probe: waiting"
            stack.addArrangedSubview(probeLabel)
        }
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            stack.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: view.trailingAnchor),
        ])
        web.load(URLRequest(url: startURL))
    }

    @objc private func done() { dismiss(animated: true) { HubViewPlugin.hubClosed() } }
    @objc private func back() { if web.canGoBack { web.goBack() } }

    // MARK: links
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        let scheme = url.scheme?.lowercased() ?? ""
        if action.targetFrame == nil {           // target=_blank, window.open
            openOutside(url); decisionHandler(.cancel); return
        }
        if action.targetFrame?.isMainFrame == false { decisionHandler(.allow); return }   // embeds
        let path = url.path.lowercased()
        if Hub.isHub(url) && (path.hasSuffix(".pdf") || path.hasSuffix(".ics")) {
            download(url, mime: path.hasSuffix(".pdf") ? Hub.pdf : Hub.ics); decisionHandler(.cancel); return
        }
        if Hub.staysInside(url) || ["about", "data", "blob"].contains(scheme) { decisionHandler(.allow); return }
        openOutside(url); decisionHandler(.cancel)
    }

    // A Hub response that is a PDF or calendar file (e.g. served with no .pdf in the address).
    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let mime = response.response.mimeType?.lowercased() ?? ""
        if response.isForMainFrame, let url = response.response.url, mime == Hub.pdf || mime == Hub.ics {
            decisionHandler(.cancel); download(url, mime: mime); return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { openOutside(url) }
        return nil
    }

    private func openOutside(_ url: URL) {
        NSLog("MSHHubProbe outside %@", Hub.forLog(url))
        UIApplication.shared.open(url)
    }

    // MARK: files: PDFs to the share sheet, .ics to Add to calendar

    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) {
        guard m.name == "MSHAppFile", let body = m.body as? [String: Any],
              let b64 = body["data"] as? String, let data = Data(base64Encoded: b64) else { return }
        let name = (body["name"] as? String) ?? "file"
        if let file = writeTemp(name, data) { handOff(file, mime: (body["mime"] as? String) ?? "") }
    }

    /// A Hub file behind the login: fetch it with the view's cookies.
    private func download(_ url: URL, mime: String) {
        guard Hub.isHub(url) else { openOutside(url); return }
        WKWebsiteDataStore.default().httpCookieStore.getAllCookies { [weak self] cookies in
            var req = URLRequest(url: url)
            HTTPCookie.requestHeaderFields(with: cookies.filter { url.host?.lowercased().hasSuffix($0.domain.trimmingCharacters(in: CharacterSet(charactersIn: ".")).lowercased()) ?? false })
                .forEach { req.setValue($0.value, forHTTPHeaderField: $0.key) }
            URLSession.shared.dataTask(with: req) { data, resp, _ in
                guard let data = data else { return }
                let name = resp?.suggestedFilename ?? url.lastPathComponent
                let type = resp?.mimeType ?? mime
                DispatchQueue.main.async {
                    guard let self = self, let file = self.writeTemp(name, data) else { return }
                    self.handOff(file, mime: type)
                }
            }.resume()
        }
    }

    private func writeTemp(_ name: String, _ data: Data) -> URL? {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("hub-files", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let safe = name.replacingOccurrences(of: "[^A-Za-z0-9._-]", with: "_", options: .regularExpression)
        let file = dir.appendingPathComponent(safe.isEmpty ? "file" : safe)
        do { try data.write(to: file, options: .atomic); return file } catch { return nil }
    }

    private func handOff(_ file: URL, mime: String) {
        let m = mime.lowercased()
        if m.contains("calendar") || file.pathExtension.lowercased() == "ics" { addToCalendar(file); return }
        let share = UIActivityViewController(activityItems: [file], applicationActivities: nil)
        share.popoverPresentationController?.sourceView = view
        share.popoverPresentationController?.sourceRect = CGRect(x: view.bounds.midX, y: view.bounds.midY, width: 1, height: 1)
        present(share, animated: true)
    }

    /// One event: the system Add event screen (iOS 17+, no calendar permission needed).
    /// Several events, or older iOS: the system preview, which offers Add All to Calendar.
    private func addToCalendar(_ file: URL) {
        let events = (try? String(contentsOf: file, encoding: .utf8)).map(IcsEvent.parse) ?? []
        if #available(iOS 17.0, *), events.count == 1 {
            let store = EKEventStore()
            let ev = EKEvent(eventStore: store)
            events[0].fill(ev)
            let edit = EKEventEditViewController()
            edit.eventStore = store
            edit.event = ev
            edit.editViewDelegate = self
            present(edit, animated: true)
            return
        }
        previewURL = file
        let ql = QLPreviewController()
        ql.dataSource = self
        present(ql, animated: true)
    }

    func eventEditViewController(_ controller: EKEventEditViewController, didCompleteWith action: EKEventEditViewAction) {
        controller.dismiss(animated: true)
    }

    func numberOfPreviewItems(in controller: QLPreviewController) -> Int { previewURL == nil ? 0 : 1 }
    func previewController(_ controller: QLPreviewController, previewItemAt index: Int) -> QLPreviewItem {
        (previewURL ?? URL(fileURLWithPath: "/")) as NSURL
    }

    // MARK: probe
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard probe else { return }
        runProbe("load")
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { [weak self] in self?.runProbe("6s") }
        DispatchQueue.main.asyncAfter(deadline: .now() + 15) { [weak self] in self?.runProbe("15s") }
    }

    private func runProbe(_ when: String) {
        web?.evaluateJavaScript(Self.probeJS) { [weak self] result, _ in
            let json = (result as? String) ?? "null"
            NSLog("MSHHubProbe %@ %@", when, json)
            self?.probeLabel.text = "probe \(when): \(json)"
        }
    }
}


/// The few .ics fields Add to calendar needs (RFC 5545, as the Hub writes them).
struct IcsEvent {
    var summary = "", notes = "", location = ""
    var start: Date?, end: Date?
    var allDay = false

    static func parse(_ text: String) -> [IcsEvent] {
        let unfolded = text.replacingOccurrences(of: "\r\n ", with: "").replacingOccurrences(of: "\n ", with: "")
        var out: [IcsEvent] = []
        var cur: IcsEvent?
        for raw in unfolded.components(separatedBy: .newlines) {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line == "BEGIN:VEVENT" { cur = IcsEvent(); continue }
            if line == "END:VEVENT" { if let e = cur, e.start != nil { out.append(e) }; cur = nil; continue }
            guard cur != nil, let colon = line.firstIndex(of: ":") else { continue }
            let key = line[..<colon].split(separator: ";").first.map(String.init)?.uppercased() ?? ""
            let value = String(line[line.index(after: colon)...])
            switch key {
            case "SUMMARY": cur?.summary = unescape(value)
            case "DESCRIPTION": cur?.notes = unescape(value)
            case "LOCATION": cur?.location = unescape(value)
            case "DTSTART": cur?.allDay = !value.contains("T"); cur?.start = date(value)
            case "DTEND": cur?.end = date(value)
            default: break
            }
        }
        return out
    }

    static func unescape(_ s: String) -> String {
        s.replacingOccurrences(of: "\\n", with: "\n").replacingOccurrences(of: "\\N", with: "\n")
            .replacingOccurrences(of: "\\,", with: ",").replacingOccurrences(of: "\\;", with: ";")
            .replacingOccurrences(of: "\\\\", with: "\\")
    }

    static func date(_ v: String) -> Date? {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        if v.contains("T") {
            f.timeZone = v.hasSuffix("Z") ? TimeZone(identifier: "UTC") : .current
            f.dateFormat = "yyyyMMdd'T'HHmmss"
            return f.date(from: String(v.prefix(15)))
        }
        f.timeZone = .current
        f.dateFormat = "yyyyMMdd"
        return f.date(from: String(v.prefix(8)))
    }

    func fill(_ ev: EKEvent) {
        ev.title = summary
        ev.notes = notes
        ev.location = location.isEmpty ? nil : location
        ev.isAllDay = allDay
        ev.startDate = start
        if let s = start {
            let e = end ?? s
            ev.endDate = allDay ? max(s, e.addingTimeInterval(-1)) : max(s, e)
        }
    }
}
