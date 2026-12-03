import AppKit
import WebKit

/// The engine's web UI (library, add a show, settings) in a plain window.
@MainActor
final class WebUIWindow: NSObject, WKNavigationDelegate, NSWindowDelegate, WKScriptMessageHandler {
    nonisolated static let base = "http://127.0.0.1:8000/ui/"

    nonisolated static func url(route: String) -> URL {
        // `base` is a constant, valid URL string.
        URL(string: route.isEmpty ? base : base + "#/" + route) ?? URL(fileURLWithPath: "/")
    }

    private var window: NSWindow?
    private var webView: WKWebView?
    var onLibraryChanged: (() -> Void)?

    func open(route: String) {
        EditMenu.install()   // ⌘V etc. only reach the web view through a main menu
        let target = Self.url(route: route)
        if let window, let webView {
            // Same page, new route: changing only the hash keeps typed text; otherwise load.
            if webView.url?.absoluteString.hasPrefix(Self.base) == true {
                webView.evaluateJavaScript("location.hash = '#/\(route)'", completionHandler: nil)
            } else {
                webView.load(URLRequest(url: target))
            }
            show(window)
            return
        }
        let configuration = WKWebViewConfiguration()
        configuration.userContentController.add(self, name: "libraryChanged")
        let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 980, height: 760), configuration: configuration)
        web.navigationDelegate = self
        // The web view kept an old copy of the UI after it was rebuilt: start from a clean cache.
        WKWebsiteDataStore.default().removeData(
            ofTypes: [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache],
            modifiedSince: .distantPast) { web.load(URLRequest(url: target)) }
        let win = NSWindow(contentRect: web.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                           backing: .buffered, defer: false)
        win.title = "Goldfish Brain"
        win.contentView = web
        win.isReleasedWhenClosed = false
        win.delegate = self
        win.center()
        webView = web
        window = win
        show(win)
    }

    /// The red button only hides the window; the shortcuts keep listening. Make that explicit and let the user quit.
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        let alert = NSAlert()
        alert.messageText = "Close the window, or quit Goldfish Brain?"
        alert.informativeText = "If it keeps running, ⌘⇧X, ⌘⇧E and ⌘⇧R still work while you watch. Quitting stops everything, including the shortcuts."
        alert.addButton(withTitle: "Keep running")
        alert.addButton(withTitle: "Quit")
        alert.addButton(withTitle: "Cancel")
        switch alert.runModal() {
        case .alertFirstButtonReturn: return true
        case .alertSecondButtonReturn: NSApp.terminate(nil); return false
        default: return false
        }
    }

    private func show(_ window: NSWindow) {
        // A deliberate click on a menu item: fine to bring Goldfish Brain forward (unlike the popup).
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
    }

    nonisolated func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        MainActor.assumeIsolated {
            let origin = message.frameInfo.securityOrigin
            guard message.name == "libraryChanged", message.body as? String == "updated",
                  message.frameInfo.isMainFrame, origin.protocol == "http",
                  origin.host == "127.0.0.1", origin.port == 8000 else { return }
            onLibraryChanged?()
        }
    }

    nonisolated func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let html = "<body style='font:16px -apple-system;padding:40px'>Goldfish Brain is still starting. Close this window and open it again in a few seconds.</body>"
        MainActor.assumeIsolated { webView.loadHTMLString(html, baseURL: nil) }
    }
}
