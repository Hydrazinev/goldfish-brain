import XCTest
@testable import GoldfishBrain

private struct FakeChrome: ChromeBridge {
    var reply: String?
    var delay: TimeInterval = 0
    func isRunning() -> Bool { true }
    func activeTab() -> (url: String, title: String)? { nil }
    func runJS(_ js: String) -> String? {
        if delay > 0 { Thread.sleep(forTimeInterval: delay) }
        return reply
    }
}

final class PlaybackProgressTests: XCTestCase {
    private func reading(_ seconds: Double, at: Double) -> PlaybackReading {
        PlaybackReading(watchId: "55", progress: seconds/1000, seconds: seconds, duration: 1000,
            videoNonce: "video-A", seeks: 0, seeking: false, sampledAt: at)
    }

    private func anchor(_ before: PlaybackReading?, _ after: PlaybackReading?,
                        episode: ResolvedEpisode = ResolvedEpisode(season: 1, episode: 2, source: .chrome, watchId: "55")) -> PlaybackAnchor? {
        PlaybackProgress.anchor(before: before, after: after, episode: episode,
            captureStarted: Date(timeIntervalSince1970: 1000.1), captureEnded: Date(timeIntervalSince1970: 1000.9))
    }

    func testCaptureClockUsesBeforePositionAndAfterBoundForVisualEvidence() {
        let value = anchor(reading(60, at: 1000), reading(61, at: 1001))
        XCTAssertEqual(value?.seconds, 60)
        XCTAssertEqual(value?.observedAt, 61)
        XCTAssertEqual(value?.watchId, "55")
    }

    func testJSONReadingHasValidatedTimeAndExportsExactScriptsForBrowserCheck() throws {
        let raw = #"{"watchId":"55","seconds":60,"duration":1000,"videoNonce":"A","seeks":0,"seeking":false,"sampledAt":1000,"subtitle":"Visible dialogue."}"#
        let r = try XCTUnwrap(PlaybackProgress.parseReading(raw))
        XCTAssertEqual(r.progress,0.06)
        XCTAssertEqual(r.subtitle,"Visible dialogue.")
        XCTAssertNil(PlaybackProgress.parseReading(raw.replacingOccurrences(of:"\"seconds\":60",with:"\"seconds\":1001")))
        let data = try JSONSerialization.data(withJSONObject: ["clock":PlaybackProgress.js,
            "captions":PlaybackProgress.script(includeSubtitles:true)])
        try data.write(to:URL(fileURLWithPath:"/private/tmp/goldfish-subtitle-scripts.json"))
    }

    func testClockRejectsSeekRoundTripRewindStaleAndCutChange() {
        let before = reading(60, at: 1000)
        var after = reading(61, at: 1001)
        after.seeks = 1
        XCTAssertNil(anchor(before, after), "A seek away and back is still uncertain")
        after = reading(59, at: 1001)
        XCTAssertNil(anchor(before, after), "Rewound during capture")
        after = reading(61, at: 1001); after.duration = 1200
        XCTAssertNil(anchor(before, after))
        after = reading(61, at: 1001); after.videoNonce = "video-B"
        XCTAssertNil(anchor(before, after))
        after = reading(61, at: 1001); after.watchId = "56"
        XCTAssertNil(anchor(before, after))
        XCTAssertNil(anchor(reading(60, at: 990), reading(61, at: 1001)))
        XCTAssertNil(anchor(before, reading(500, at: 1001)), "Unobserved seek-sized jump")
    }

    func testClockRequiresProvenSeasonAndFiniteFreshData() {
        let a = reading(60, at: 1000), b = reading(61, at: 1001)
        XCTAssertNil(anchor(a, b, episode: ResolvedEpisode(season: 1, episode: 2, source: .chrome,
            seasonKnown: false, watchId: "55")))
        XCTAssertNil(anchor(a, b, episode: ResolvedEpisode(season: 1, episode: 2, source: .stored)))
        var invalid = a; invalid.seconds = .nan
        XCTAssertNil(anchor(invalid, b))
        invalid = a; invalid.seeking = true
        XCTAssertNil(anchor(invalid, b))
        XCTAssertNil(anchor(nil,b))
    }

    @MainActor func testCaptionObservationRequiresSameVideoFreshClock() {
        var r = reading(60, at: 1000)
        r.subtitle = "A visible line."
        let now = Date(timeIntervalSince1970: 1001)
        XCTAssertEqual(SubtitleMonitor.observation(r,watchId: "55",duration: 1000,nonce: "video-A",now: now)?.subtitle,
            "A visible line.")
        XCTAssertNil(SubtitleMonitor.observation(r,watchId: "56",duration: 1000,nonce: "video-A",now: now))
        XCTAssertNil(SubtitleMonitor.observation(r,watchId: "55",duration: 1500,nonce: "video-A",now: now))
        XCTAssertNil(SubtitleMonitor.observation(r,watchId: "55",duration: 1000,nonce: "video-B",now: now))
        XCTAssertNil(SubtitleMonitor.observation(r,watchId: "55",duration: 1000,nonce: "video-A",now: Date(timeIntervalSince1970: 1010)))
    }

    func testAskSendsFrozenCaptureClockWithoutAnotherRead() throws {
        let p = PlaybackAnchor(watchId: "55",seconds: 60,duration: 1000,observedAt: 61,contextEpoch: "epoch-A")
        let request = AskRequest(question: "Why?",jpeg: Data([1,2]),showId: "show",season: 1,episode: 2,
                                 progress: 0.06,mode: .react,playback: p)
        let urlRequest = try AskClient().makeURLRequest(request)
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: urlRequest.httpBody!) as? [String: Any])
        let clock = try XCTUnwrap(body["playback"] as? [String: Any])
        XCTAssertEqual(clock["watch_id"] as? String,"55")
        XCTAssertEqual(clock["seconds"] as? Double,60)
        XCTAssertEqual(clock["observed_at"] as? Double,61)
        XCTAssertEqual(clock["context_epoch"] as? String,"epoch-A")
    }

    func testTimedStoryPayloadIsRejectedForPossibleCards() throws {
        let decoder = JSONDecoder(); decoder.keyDecodingStrategy = .convertFromSnakeCase
        let text = #"{"character_id":"mara","name":"Mara","confidence":0.9,"subtitle_note":{"text":"Mara checks the gate.","season":1,"episode":2,"reveal_at":60,"current_episode":true,"policy":"observed_subtitles","origin":"ai"}}"#
        var card = try decoder.decode(CharacterCard.self,from: Data(text.utf8))
        XCTAssertEqual(card.reminderSummary,"Mara checks the gate.")
        XCTAssertTrue(card.summaryProvenance.contains("AI"))
        card.possible = true
        XCTAssertNil(card.reminderSummary)
    }

    func testParseAndClamp() {
        XCTAssertEqual(PlaybackProgress.parse("0.42"), 0.42)
        XCTAssertEqual(PlaybackProgress.parse(" 0.9\n"), 0.9)
        XCTAssertEqual(PlaybackProgress.parse("1.0003"), 1)
        XCTAssertEqual(PlaybackProgress.parse("-0.2"), 0)
    }

    func testParseReadingSplitsIdAndProgressAndSurvivesJunk() {
        XCTAssertEqual(PlaybackProgress.parseReading("81234|0.42"), PlaybackReading(watchId: "81234", progress: 0.42))
        XCTAssertEqual(PlaybackProgress.parseReading("81234|"), PlaybackReading(watchId: "81234", progress: nil))
        XCTAssertEqual(PlaybackProgress.parseReading("|0.5"), PlaybackReading(watchId: nil, progress: 0.5))
        XCTAssertEqual(PlaybackProgress.parseReading("abc|0.5"), PlaybackReading(watchId: nil, progress: 0.5))
        for raw in [nil, "", "|", "jserr|||x", "81|NaN|x", "a|b"] as [String?] {
            let r = PlaybackProgress.parseReading(raw)
            XCTAssertNil(r?.progress, "\(String(describing: raw))")
        }
    }

    func testAttachableNeedsChromeEpisodeAndTheSameWatchId() {
        let chrome = ResolvedEpisode(season: 1, episode: 2, source: .chrome, watchId: "10")
        let reading = PlaybackReading(watchId: "10", progress: 0.9)
        XCTAssertEqual(PlaybackProgress.attachable(reading, to: chrome), 0.9)
        XCTAssertNil(PlaybackProgress.attachable(PlaybackReading(watchId: "11", progress: 0.9), to: chrome), "tab changed")
        XCTAssertNil(PlaybackProgress.attachable(PlaybackReading(watchId: nil, progress: 0.9), to: chrome))
        XCTAssertNil(PlaybackProgress.attachable(nil, to: chrome))
        XCTAssertNil(PlaybackProgress.attachable(reading, to: ResolvedEpisode(season: 1, episode: 2, source: .stored, watchId: "10")), "fallback episode")
        XCTAssertNil(PlaybackProgress.attachable(reading, to: ResolvedEpisode(season: 1, episode: 2, source: .ocr)))
        XCTAssertNil(PlaybackProgress.attachable(reading, to: ResolvedEpisode(season: 1, episode: 2, source: .chrome)), "no id on the episode")
    }

    func testParseRejectsJunk() {
        for raw in [nil, "", "  ", "jserr|||boom", "NaN", "Infinity", "-Infinity", "abc"] as [String?] {
            XCTAssertNil(PlaybackProgress.parse(raw), "\(String(describing: raw))")
        }
    }

    func testScriptMatchesThePythonOne() {
        XCTAssertTrue(PlaybackProgress.js.contains("document.querySelector('video')"))
        XCTAssertTrue(PlaybackProgress.js.contains("location.pathname"))
        XCTAssertTrue(PlaybackProgress.js.contains("v.currentTime/v.duration"))
    }

    func testReadReturnsParsedValue() async {
        let value = await PlaybackProgress.read(from: FakeChrome(reply: "81234|0.95"))
        XCTAssertEqual(value, PlaybackReading(watchId: "81234", progress: 0.95))
        let none = await PlaybackProgress.read(from: FakeChrome(reply: nil))
        XCTAssertNil(none)
    }

    func testSlowChromeGivesUpAfterTheTimeout() async {
        let start = Date()
        let value = await PlaybackProgress.read(from: FakeChrome(reply: "0.95", delay: 1.5), timeout: 0.2)
        XCTAssertNil(value)
        XCTAssertLessThan(Date().timeIntervalSince(start), 1.0)
    }
}

final class ChromeInstanceCheckTests: XCTestCase {
    func testOnlyMoreThanOneCounts() {
        var n = 0
        let check = ChromeInstanceCheck(count: { n })
        XCTAssertFalse(check.hasMultiple())
        n = 1; XCTAssertFalse(check.hasMultiple())
        n = 2; XCTAssertTrue(check.hasMultiple())
        n = 1; XCTAssertFalse(check.hasMultiple())
    }
}

final class WatchIdTests: XCTestCase {
    func testWatchIdFromUrl() {
        XCTAssertEqual(ChromeParsers.watchId(url: "https://www.netflix.com/watch/81234567?trackId=1"), "81234567")
        XCTAssertNil(ChromeParsers.watchId(url: "https://www.netflix.com/browse"))
    }
}
