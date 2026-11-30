import XCTest
@testable import GoldfishBrain

final class ChromeWindowPickerTests: XCTestCase {
    private func win(_ id: UInt32, _ bundle: String? = "com.google.Chrome", layer: Int = 0, onScreen: Bool = true,
                     w: CGFloat = 1200, h: CGFloat = 800) -> ChromeWindowPicker.Candidate {
        .init(windowID: id, bundleID: bundle, layer: layer, onScreen: onScreen, frame: CGRect(x: 0, y: 0, width: w, height: h))
    }

    func testPicksTheFrontMostChromeWindowIgnoringOtherApps() {
        let list = [win(1, "com.apple.MobileSMS"), win(2, "com.apple.mail"), win(3), win(4)]
        XCTAssertEqual(ChromeWindowPicker.choose(from: list), 3)
    }

    func testSkipsMenusMinimisedAndTinyChromeWindows() {
        let list = [win(1, layer: 25), win(2, onScreen: false), win(3, w: 100, h: 60), win(4)]
        XCTAssertEqual(ChromeWindowPicker.choose(from: list), 4)
    }

    func testOtherBrowsersAndOurOwnWindowsNeverCount() {
        let list = [win(1, "com.apple.Safari"), win(2, "org.mozilla.firefox"), win(3, "com.google.Chrome.canary"), win(4, nil)]
        XCTAssertNil(ChromeWindowPicker.choose(from: list))
    }

    func testNoWindowsMeansNil() {
        XCTAssertNil(ChromeWindowPicker.choose(from: []))
    }

    private var verified: ChromeWindowPicker.VerifiedWindow {
        .parse("42|||https://www.netflix.com/watch/123|||Netflix|||0|||0|||1200|||800")!
    }

    func testVerifiedCaptureNeverPicksAnUnrelatedChromeWindow() {
        var mail = win(1); mail.title = "Gmail"
        var netflix = win(2); netflix.title = "Netflix"
        XCTAssertEqual(ChromeWindowPicker.verifiedChoice(from: [mail, netflix], window: verified), 2)
        XCTAssertNil(ChromeWindowPicker.verifiedChoice(from: [mail], window: verified))
        var duplicate = netflix; duplicate = .init(windowID: 3, bundleID: duplicate.bundleID,
            layer: duplicate.layer, onScreen: duplicate.onScreen, frame: duplicate.frame, title: duplicate.title)
        XCTAssertNil(ChromeWindowPicker.verifiedChoice(from: [netflix, duplicate], window: verified))
    }

    func testUntrustedURLsNeverCountAsNetflixPlayback() {
        for url in ["https://mail.google.com", "https://netflix.com.evil.test/watch/1",
                    "https://evil.test/?next=netflix.com/watch/1", "http://netflix.com/watch/1"] {
            XCTAssertNil(ChromeWindowPicker.VerifiedWindow.parse("42|||\(url)|||Netflix|||0|||0|||1200|||800"))
        }
    }

    func testTabSwitchDuringCaptureDiscardsImage() async {
        var candidate = win(2); candidate.title = "Netflix"
        var reads = 0
        let window = verified
        do {
            let _: String = try await ChromeWindowPicker.captureVerified(candidates: [candidate], readWindow: {
                reads += 1; return reads == 1 ? window : nil
            }, capture: { _ in "must be discarded" })
            XCTFail("A changed window must never reach the uploader")
        } catch { XCTAssertEqual(error as? CaptureError, .noChromeWindow) }
    }

    func testStableVerifiedNetflixWindowReturnsImage() async throws {
        var candidate = win(2); candidate.title = "Netflix"
        let window = verified
        let image = try await ChromeWindowPicker.captureVerified(candidates: [candidate],
            readWindow: { window }, capture: { id in XCTAssertEqual(id, 2); return "safe test image" })
        XCTAssertEqual(image, "safe test image")
    }
}
