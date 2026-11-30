import XCTest
@testable import GoldfishBrain

final class SmokeTests: XCTestCase {
    func testAppModuleLoads() {
        XCTAssertNotNil(Bundle(for: AppDelegate.self).bundleIdentifier)
    }
}
