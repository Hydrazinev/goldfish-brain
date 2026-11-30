import CoreGraphics
import Foundation

/// Picks the one window Ask and React may upload. Pure, so it is tested with fakes.
enum ChromeWindowPicker {
    static let chromeBundleID = "com.google.Chrome"

    struct Candidate: Equatable {
        let windowID: UInt32
        let bundleID: String?
        let layer: Int
        let onScreen: Bool
        let frame: CGRect
        var title: String? = nil
    }

    struct VerifiedWindow: Equatable {
        let identity: String
        let url: String
        let title: String
        let frame: CGRect

        var hasNetflixURL: Bool {
            guard let u = URLComponents(string: url) else { return false }
            return u.scheme == "https" && ["netflix.com", "www.netflix.com"].contains(u.host?.lowercased() ?? "")
                && u.user == nil && u.password == nil && (u.port == nil || u.port == 443)
                && u.path.hasPrefix("/watch/") && u.path.count > 7
        }

        static func parse(_ raw: String) -> Self? {
            let p = raw.trimmingCharacters(in: .whitespacesAndNewlines).components(separatedBy: "|||")
            guard p.count == 7, !p[0].isEmpty, !p[2].isEmpty,
                  let url = URLComponents(string: p[1]), url.scheme == "https",
                  ["netflix.com", "www.netflix.com"].contains(url.host?.lowercased() ?? ""),
                  url.user == nil, url.password == nil, url.port == nil || url.port == 443,
                  url.path.hasPrefix("/watch/"), url.path.count > 7,
                  let l = Double(p[3]), let t = Double(p[4]), let r = Double(p[5]), let b = Double(p[6]),
                  [l,t,r,b].allSatisfy({ $0.isFinite }), r > l, b > t else { return nil }
            return .init(identity: p[0], url: p[1], title: p[2], frame: CGRect(x: l, y: t, width: r-l, height: b-t))
        }
    }

    static let foregroundWindowScript = """
    if application "Google Chrome" is running then
        tell application "Google Chrome"
            if (count of windows) > 0 then
                set w to front window
                set t to active tab of w
                set b to bounds of w
                return (id of w as text) & "|||" & (URL of t) & "|||" & (name of w) & "|||" & (item 1 of b as text) & "|||" & (item 2 of b as text) & "|||" & (item 3 of b as text) & "|||" & (item 4 of b as text)
            end if
        end tell
    end if
    return ""
    """

    static func readForegroundWindow() -> VerifiedWindow? {
        guard let raw = NSAppleScriptRunner(timeout: 2).run(foregroundWindowScript) else { return nil }
        return VerifiedWindow.parse(raw)
    }

    /// Bind a verified Netflix tab to exactly one capture window; ambiguity means no upload.
    static func verifiedChoice(from candidates: [Candidate], window: VerifiedWindow) -> UInt32? {
        guard window.hasNetflixURL, !window.title.isEmpty else { return nil }
        let matches = candidates.filter { c in
            c.bundleID == chromeBundleID && c.layer == 0 && c.onScreen && c.title == window.title
                && c.frame.width >= 200 && c.frame.height >= 150
                && abs(c.frame.minX-window.frame.minX) <= 2 && abs(c.frame.minY-window.frame.minY) <= 2
                && abs(c.frame.width-window.frame.width) <= 2 && abs(c.frame.height-window.frame.height) <= 2
        }
        return matches.count == 1 ? matches[0].windowID : nil
    }

    static func captureVerified<Image>(candidates: [Candidate],
        readWindow: () async -> VerifiedWindow?, capture: (UInt32) async throws -> Image) async throws -> Image {
        guard let before = await readWindow(), let id = verifiedChoice(from: candidates, window: before) else {
            throw CaptureError.noChromeWindow
        }
        let image = try await capture(id)
        guard await readWindow() == before else { throw CaptureError.noChromeWindow }
        return image
    }

    /// The front-most ordinary Google Chrome window; `candidates` are ordered front to back.
    /// Skips other apps, menus/toolbars (layer != 0), minimised or off-screen windows and tiny helper windows.
    static func choose(from candidates: [Candidate]) -> UInt32? {
        candidates.first {
            $0.bundleID == chromeBundleID && $0.layer == 0 && $0.onScreen
                && $0.frame.width >= 200 && $0.frame.height >= 150
        }?.windowID
    }

    /// Live: window number -> position in the on-screen list (0 = front-most). Reads geometry only.
    static func zOrderRank() -> [UInt32: Int] {
        guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
                as? [[String: Any]] else { return [:] }
        var rank: [UInt32: Int] = [:]
        for (i, info) in list.enumerated() {
            if let n = info["kCGWindowNumber"] as? NSNumber { rank[n.uint32Value] = i }
        }
        return rank
    }
}
