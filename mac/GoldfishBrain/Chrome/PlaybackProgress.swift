import AppKit
import Foundation

/// What the Netflix tab said at one moment: which title (`/watch/<id>`) and how far through it (0...1).
struct PlaybackReading: Equatable, Sendable {
    var watchId: String?
    var progress: Double?
    var seconds: Double? = nil
    var duration: Double? = nil
    var videoNonce: String? = nil
    var seeks: Int? = nil
    var seeking: Bool? = nil
    var sampledAt: Double? = nil
    var subtitle: String? = nil
}

/// The conservative position tied to a captured frame, not a later time at Submit.
struct PlaybackAnchor: Equatable, Sendable {
    let watchId: String
    let seconds: Double
    let duration: Double
    var subtitle: String? = nil
    var observedAt: Double? = nil
    var contextEpoch: String? = nil
    var json: [String: Any] {
        var body: [String: Any] = ["watch_id": watchId, "seconds": seconds, "duration": duration]
        if let subtitle { body["subtitle"] = subtitle }
        if let observedAt { body["observed_at"] = observedAt }
        if let contextEpoch { body["context_epoch"] = contextEpoch }
        return body
    }
}

/// How far through the video the viewer is (0...1), read from the Netflix `<video>` via Chrome.
/// It is only a number: nothing else leaves the Mac because of it.
enum PlaybackProgress {
    /// "watchId|progress", e.g. "81234567|0.42" (either part may be empty).
    static var js: String { script(includeSubtitles: false) }

    /// Read only visible captions / active cues. Never enumerate a future subtitle track.
    static func script(includeSubtitles: Bool) -> String {
        """
        (function(){var m=location.pathname.match(/^\\/watch\\/(\\d+)/);var v=document.querySelector('video');
        if(!/^(www\\.)?netflix\\.com$/.test(location.hostname))return '';
        if(!m||!v||!isFinite(v.duration)||v.duration<=0)return '';
        if(!v.__goldfishClock){v.__goldfishClock={nonce:String(Date.now())+'-'+Math.random(),seeks:0,domSafe:false};
        v.addEventListener('seeking',function(){v.__goldfishClock.seeks++;v.__goldfishClock.domSafe=false})}
        var subtitle='';
        if(\(includeSubtitles ? "true" : "false")){
          var parts=[];
          for(var i=0;i<v.textTracks.length;i++){var t=v.textTracks[i];
            if(t.mode!=='showing')continue;
            var cues=t.activeCues||[];
            for(var j=0;j<cues.length;j++){var c=cues[j];
              if(c.startTime<=v.currentTime&&c.endTime>=v.currentTime&&typeof c.text==='string')parts.push(c.text)}}
          if(!parts.length){var nodes=document.querySelectorAll('.player-timedtext-text-container');
            for(var k=0;k<nodes.length;k++){var n=nodes[k];
              if(n.getClientRects().length&&getComputedStyle(n).visibility!=='hidden'&&getComputedStyle(n).opacity!=='0'){
                var tx=n.innerText;if(tx)parts.push(tx)}}
            if(!parts.join('').trim())v.__goldfishClock.domSafe=true;
            else if(!v.__goldfishClock.domSafe)parts=[];}
          subtitle=parts.join(' ').replace(/\\s+/g,' ').trim().slice(0,1000);
        }
        return JSON.stringify({watchId:m[1],progress:v.currentTime/v.duration,seconds:v.currentTime,
          duration:v.duration,videoNonce:v.__goldfishClock.nonce,seeks:v.__goldfishClock.seeks,
          seeking:v.seeking,sampledAt:Date.now()/1000,subtitle:subtitle||null})})()
        """
    }

    /// "0.42" or "id|0.42" -> 0.42, clamped to 0...1. Nil for empty, "jserr|||…", NaN/Infinity or anything non-numeric.
    static func parse(_ raw: String?) -> Double? { parseReading(raw)?.progress }

    /// "81234567|0.42" -> (id, 0.42); a bare "0.42" is progress with no id. Nil for junk and script errors.
    static func parseReading(_ raw: String?) -> PlaybackReading? {
        guard let text = raw?.trimmingCharacters(in: .whitespacesAndNewlines),
              !text.isEmpty, !text.hasPrefix("jserr") else { return nil }
        if text.hasPrefix("{") {
            guard let data = text.data(using: .utf8),
                  let value = try? JSONDecoder().decode(WireReading.self, from: data),
                  value.seconds.isFinite, value.duration.isFinite, value.duration > 0, value.duration <= 86400,
                  value.seconds >= 0, value.seconds <= value.duration, value.seeks >= 0,
                  value.sampledAt.isFinite, !value.videoNonce.isEmpty,
                  !value.watchId.isEmpty, value.watchId.count <= 20,
                  value.watchId.allSatisfy({ "0123456789".contains($0) }) else { return nil }
            return PlaybackReading(watchId: value.watchId, progress: value.seconds/value.duration,
                seconds: value.seconds, duration: value.duration, videoNonce: value.videoNonce,
                seeks: value.seeks, seeking: value.seeking, sampledAt: value.sampledAt,
                subtitle: value.subtitle.flatMap { $0.isEmpty ? nil : String($0.prefix(1000)) })
        }
        let parts = text.split(separator: "|", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
        let idPart = parts.count == 2 ? parts[0] : ""
        let numberPart = parts.count == 2 ? parts[1] : parts[0]
        let id = idPart.isEmpty || !idPart.allSatisfy(\.isNumber) ? nil : idPart
        var progress: Double?
        if let value = Double(numberPart.trimmingCharacters(in: .whitespaces)), value.isFinite {
            progress = min(1, max(0, value))
        }
        if id == nil && progress == nil { return nil }
        return PlaybackReading(watchId: id, progress: progress)
    }

    /// The progress to send with a capture: only when the episode came from Chrome detection and the tab's
    /// watch id when progress was read is the one the episode was detected on. Anything else is nil.
    static func attachable(_ reading: PlaybackReading?, to episode: ResolvedEpisode) -> Double? {
        guard episode.source == .chrome, let id = episode.watchId, !id.isEmpty,
              let reading, reading.watchId == id else { return nil }
        return reading.progress
    }

    /// Both samples bracket the capture and describe the same video element without a seek.
    /// A rewind, cut change, stale reading or unproven episode withholds timed story context.
    static func anchor(before: PlaybackReading?, after: PlaybackReading?, episode: ResolvedEpisode,
                       captureStarted: Date, captureEnded: Date) -> PlaybackAnchor? {
        guard episode.source == .chrome, episode.seasonKnown,
              let a = before, let b = after, let id = episode.watchId,
              a.watchId == id, b.watchId == id,
              let x = a.seconds, let y = b.seconds, let d = a.duration, let endD = b.duration,
              x.isFinite, y.isFinite, d.isFinite, d > 0, d <= 86400,
              x >= 0, y >= x, y <= d, abs(d-endD) <= 1,
              let nonce = a.videoNonce, !nonce.isEmpty, nonce == b.videoNonce,
              let seeks = a.seeks, seeks == b.seeks, a.seeking == false, b.seeking == false,
              let ta = a.sampledAt, let tb = b.sampledAt, ta.isFinite, tb.isFinite,
              ta <= captureStarted.timeIntervalSince1970 + 0.05,
              ta >= captureStarted.timeIntervalSince1970 - 2,
              tb >= captureEnded.timeIntervalSince1970 - 0.05,
              tb <= captureEnded.timeIntervalSince1970 + 2,
              tb >= ta, tb-ta <= 10, y-x <= max(1, (tb-ta)*4 + 0.5) else { return nil }
        return PlaybackAnchor(watchId: id, seconds: x, duration: d, subtitle: a.subtitle, observedAt: y)
    }

    /// Reads the tab off the main thread (AppleScript can block for seconds) and gives up
    /// after `timeout`, returning nil, so a slow Chrome never delays the card.
    static func read(from chrome: ChromeBridge, timeout: TimeInterval = 1, includeSubtitles: Bool = false) async -> PlaybackReading? {
        await withCheckedContinuation { (continuation: CheckedContinuation<PlaybackReading?, Never>) in
            let once = Once(continuation)
            DispatchQueue.global(qos: .userInitiated).async {
                once.resume(parseReading(chrome.runJS(script(includeSubtitles: includeSubtitles))))
            }
            DispatchQueue.global().asyncAfter(deadline: .now() + timeout) { once.resume(nil) }
        }
    }

    private struct WireReading: Decodable {
        let watchId: String
        let seconds: Double
        let duration: Double
        let videoNonce: String
        let seeks: Int
        let seeking: Bool
        let sampledAt: Double
        let subtitle: String?
    }

    private final class Once: @unchecked Sendable {
        private let lock = NSLock()
        private var continuation: CheckedContinuation<PlaybackReading?, Never>?
        init(_ continuation: CheckedContinuation<PlaybackReading?, Never>) { self.continuation = continuation }
        func resume(_ value: PlaybackReading?) {
            let c = lock.withLock { () -> CheckedContinuation<PlaybackReading?, Never>? in
                defer { continuation = nil }
                return continuation
            }
            c?.resume(returning: value)
        }
    }
}

/// Local, opt-in caption polling. Starts after a capture proves the episode/video association.
/// No screenshots or transcript downloads; quits with the app. A new video needs a fresh capture.
@MainActor
final class SubtitleMonitor {
    private struct Binding {
        let id = UUID()
        let showId: String
        let episode: ResolvedEpisode
        let anchor: PlaybackAnchor
        let nonce: String
    }
    private let engine: EngineClient
    private let chrome: ChromeBridge
    private var binding: Binding?
    private var task: Task<Void, Never>?

    init(engine: EngineClient, chrome: ChromeBridge) {
        self.engine = engine
        self.chrome = chrome
    }

    func bind(showId: String, episode: ResolvedEpisode, anchor: PlaybackAnchor, reading: PlaybackReading) {
        guard episode.source == .chrome, episode.seasonKnown, let nonce = reading.videoNonce else { return }
        binding = Binding(showId: showId, episode: episode, anchor: anchor, nonce: nonce)
        task?.cancel()
        task = Task { [weak self] in await self?.run() }
    }

    func stop() { task?.cancel(); task = nil; binding = nil }

    /// A single fresh reading is enough for recording visible dialogue; it cannot unlock a frame's notes.
    static func observation(_ r: PlaybackReading?, watchId: String, duration: Double,
                            nonce: String, now: Date = Date()) -> PlaybackAnchor? {
        guard let r, r.watchId == watchId, r.videoNonce == nonce, r.seeking == false,
              let seconds = r.seconds, let d = r.duration, let at = r.sampledAt,
              seconds.isFinite, d.isFinite, at.isFinite, d > 0, d <= 86400, seconds >= 0,
              seconds <= d, abs(d-duration) <= 1,
              now.timeIntervalSince1970-at >= -0.1, now.timeIntervalSince1970-at <= 2 else { return nil }
        return PlaybackAnchor(watchId: watchId, seconds: seconds, duration: d, subtitle: r.subtitle)
    }

    private func run() async {
        var state: EngineState?
        var checked = Date.distantPast
        while !Task.isCancelled, let b = binding {
            if Date().timeIntervalSince(checked) >= 5 {
                state = try? await withDeadline(3) { [engine] in try await engine.state() }
                checked = Date()
            }
            guard !Task.isCancelled, binding?.id == b.id else { return }
            if let state, state.subtitleEpoch != b.anchor.contextEpoch { binding = nil; return }
            if let state, state.subtitleContext == true,
               state.current.showId == b.showId, state.current.season == b.episode.season,
               state.current.episode == b.episode.episode {
                let reading = await PlaybackProgress.read(from: chrome, includeSubtitles: true)
                guard !Task.isCancelled, binding?.id == b.id else { return }
                if let reading, reading.watchId != b.anchor.watchId || reading.videoNonce != b.nonce {
                    binding = nil
                    return  // Never assign the next Netflix video to the previous episode.
                }
                if var playback = Self.observation(reading, watchId: b.anchor.watchId,
                        duration: b.anchor.duration, nonce: b.nonce), playback.subtitle != nil {
                    playback.contextEpoch = b.anchor.contextEpoch
                    try? await engine.observeSubtitle(showId: b.showId, season: b.episode.season,
                                                     episode: b.episode.episode, playback: playback)
                }
            }
            try? await Task.sleep(nanoseconds: 1_000_000_000)
        }
    }
}

/// More than one running Chrome (e.g. an automation copy with no windows): AppleScript may talk to the
/// wrong one, so the episode silently falls back to the stored position.
final class ChromeInstanceCheck {
    static let note = "More than one Chrome is running — episode detection may be wrong. Quit the extra copy."
    private let count: () -> Int
    private var lastCount = 0

    init(count: @escaping () -> Int = {
        NSRunningApplication.runningApplications(withBundleIdentifier: AppleScriptChrome.bundleIdentifier).count
    }) { self.count = count }

    /// True when several Chromes run. Logs when the number changes.
    func hasMultiple() -> Bool {
        let n = count()
        if n != lastCount {
            lastCount = n
            if n > 1 { Diag.log("warning: \(n) Chrome instances are running; episode detection may talk to the wrong one") }
        }
        return n > 1
    }
}
