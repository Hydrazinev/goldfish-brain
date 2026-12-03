import Foundation

/// One recognised character, as returned by the engine's `POST /identify`.
/// Story fields are null when the spoiler shield or a "limited" result withholds them.
struct CharacterCard: Decodable, Identifiable, Equatable {
    let characterId: String
    let name: String
    let actor: String?
    let role: String?
    let confidence: Double
    let status: String?
    let arcType: String?
    let firstSeenSeason: Int?
    let firstSeenEpisode: Int?
    let lastSeenSeason: Int?
    let lastSeenEpisode: Int?
    let relationshipSummary: String?
    let currentArc: String?
    let lastSeenDescription: String?
    let importanceRank: Int?
    /// True when the show has no character notes yet: identify only, show no story.
    let limited: Bool?
    /// True for a weaker match (below the normal cut-off): show it hedged, name and actor only.
    var possible: Bool? = nil
    /// Explicit user confirmation for this captured card; never changes the similarity score.
    var identityConfirmed: Bool? = nil
    /// "start" when the story text describes the start of this episode (no playback progress was sent).
    var asOf: String? = nil
    /// The actor's other well-known work ("Better Call Saul (2015)"); empty or absent until the engine has cached it.
    var alsoIn: [String]? = nil
    /// Exact episode-summary passages, selected only from completed episodes.
    var recall: SourcedRecall? = nil
    var savedNotes: SavedStoryNotes? = nil
    var storyRole: StoryRole? = nil
    var timeline: VerifiedTimeline? = nil
    var subtitleNote: SubtitleStoryNote? = nil
    var notesStatus: String? = nil

    var id: String { characterId }

    var reminderRole: StoryRole? {
        guard limited != true, possible != true, let storyRole, storyRole.isUsable else { return nil }
        return storyRole
    }

    /// Only use redacted, episode-bounded notes. Legacy biography/arc fields are not a safe fallback.
    var reminderNotes: SavedStoryNotes? {
        guard limited != true, possible != true, let savedNotes, savedNotes.isUsable else { return nil }
        return savedNotes
    }

    var reminderPassage: SourcedPassage? {
        reminderPassages.first
    }

    var reminderPassages: [SourcedPassage] {
        guard limited != true, possible != true else { return [] }
        return recall?.passages ?? []
    }

    var reminderEpisodeRecap: SourcedPassage? {
        guard limited != true, possible != true else { return nil }
        return recall?.episodeRecap
    }

    var reminderConnections: [RecallConnection] {
        guard limited != true, possible != true else { return [] }
        return recall?.visibleConnections ?? []
    }

    var reminderTimeline: [VerifiedTimeline.Event] {
        guard limited != true, possible != true, timeline?.policy == "verified_timeline" else { return [] }
        return (timeline?.events ?? []).filter(\.isUsable)
    }
    var reminderSubtitleNote: SubtitleStoryNote? {
        guard limited != true, possible != true, let subtitleNote, subtitleNote.isUsable else { return nil }
        return subtitleNote
    }
    var reminderSummary: String? {
        if reminderNotes?.origin == "user", let text = reminderNotes?.situation { return text }
        return reminderTimeline.last(where: \.currentEpisode)?.text ?? reminderSubtitleNote?.text
            ?? reminderNotes?.situation ?? reminderTimeline.last?.text ?? reminderPassage?.quote
    }
    var summaryIsCurrentSituation: Bool {
        reminderNotes?.situation != nil || reminderSubtitleNote != nil
            || reminderTimeline.contains(where: \.currentEpisode)
    }
    var summaryProvenance: String {
        if reminderNotes?.origin == "user", reminderNotes?.situation != nil { return reminderNotes!.provenance }
        if let event = reminderTimeline.last(where: \.currentEpisode) {
            return "Verified event at \(event.citation)."
        }
        if let note = reminderSubtitleNote {
            return "Generated with AI from observed subtitles through \(note.citation); may be incomplete or inaccurate."
        }
        return reminderNotes?.provenance ?? "Episode-summary excerpt from an earlier episode."
    }
}

struct VerifiedTimeline: Decodable, Equatable {
    let policy: String
    let events: [Event]
    struct Event: Decodable, Equatable {
        let eventId: String
        let text: String
        let season: Int
        let episode: Int
        let revealAt: Double
        let currentEpisode: Bool
        var isUsable: Bool { season > 0 && episode > 0 && revealAt.isFinite && revealAt >= 0
            && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && text.count <= 300 }
        var citation: String { "S\(season)E\(episode) · " + String(format: "%d:%02d", Int(revealAt)/60, Int(revealAt)%60) }
    }
}

struct SubtitleStoryNote: Decodable, Equatable {
    let text: String
    let season: Int
    let episode: Int
    let revealAt: Double
    let origin: String
    let policy: String
    let currentEpisode: Bool
    var isUsable: Bool { policy == "observed_subtitles" && origin == "ai" && season > 0 && episode > 0
        && revealAt.isFinite && revealAt >= 0 && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        && text.count <= 300 }
    var citation: String { "S\(season)E\(episode) · " + String(format: "%d:%02d", Int(revealAt)/60, Int(revealAt)%60) }
}

struct StoryRole: Decodable, Equatable {
    let text: String
    let season: Int
    let episode: Int
    let origin: String
    let policy: String
    var isUsable: Bool {
        policy == "completed_episodes_only" && ["user", "ai"].contains(origin) && season > 0 && episode > 0
            && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && text.count <= 160
    }
    var provenance: String {
        origin == "user" ? "Your saved role, established by S\(season)E\(episode)."
            : "Based on completed-episode sources with AI, through S\(season)E\(episode). May be incomplete or inaccurate."
    }
}

struct IdentifyResponse: Decodable, Equatable {
    let characters: [CharacterCard]
    let totalFacesDetected: Int
    let showId: String
    /// Present (true) when faces were found but none matched confidently.
    let lowConfidence: Bool?
    /// Present when recognised characters were withheld to avoid spoilers.
    let hiddenBySpoilerShield: Int?
}

struct SourcedPassage: Decodable, Equatable {
    let quote: String
    let season: Int
    let episode: Int
    let sourceUrl: String
    let sourceLabel: String
    let sourceSha256: String
    var citation: String { "S\(season)E\(episode)" }
    var validatedURL: URL? {
        guard season > 0, episode > 0, let u = URLComponents(string: sourceUrl),
              u.scheme == "https", u.host == "www.themoviedb.org", u.user == nil,
              u.password == nil, u.port == nil, u.query == nil, u.fragment == nil else { return nil }
        let p = u.path.split(separator: "/")
        guard p.count == 6, p[0] == "tv", let id = Int(p[1]), id > 0,
              p[2] == "season", Int(p[3]) == season,
              p[4] == "episode", Int(p[5]) == episode else { return nil }
        return u.url
    }
    var isUsable: Bool {
        !quote.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && quote.count <= 650
            && sourceLabel == "TMDB episode summary" && validatedURL != nil
            && sourceSha256.count == 64 && sourceSha256.allSatisfy { "0123456789abcdef".contains($0) }
    }
}

struct SavedStoryNotes: Decodable, Equatable {
    let relationshipSummary: String?
    let currentArc: String?
    let lastSeenDescription: String?
    let season: Int?
    let episode: Int?
    let origin: String
    let policy: String
    var history: [SavedStoryMoment]? = nil
    var isUsable: Bool {
        policy == "completed_episodes_only" && ["ai","user","mixed"].contains(origin)
            && ([currentArc,lastSeenDescription].contains { !($0?.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty ?? true) }
                || (history ?? []).contains(where: \.isUsable))
    }
    var situation: String? {
        guard let text = currentArc?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return nil }
        return text
    }
    /// Available on hover, rather than taking space away from the story.
    var provenance: String {
        let source = origin == "user" ? "Your saved note." : "Saved note generated with AI; may be inaccurate."
        guard let season, let episode else { return source }
        return "\(source) Through S\(season)E\(episode); excludes the episode you are watching."
    }
}

struct SavedStoryMoment: Decodable, Equatable {
    let text: String
    let season: Int
    let episode: Int
    let origin: String
    var isUsable: Bool {
        season > 0 && episode > 0 && ["ai", "user"].contains(origin)
            && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
}

struct RecallConnection: Decodable, Equatable, Identifiable {
    let characterId: String
    let name: String
    let label: String
    let context: SourcedPassage
    var id: String { characterId }
}

struct SourcedRecall: Decodable, Equatable {
    let previously: [SourcedPassage]
    let connections: [RecallConnection]
    let policy: String
    let status: String
    var episodeContext: SourcedPassage? = nil
    var episodeRecap: SourcedPassage? {
        guard policy == "completed_episodes_only", let episodeContext, episodeContext.isUsable else { return nil }
        return episodeContext
    }
    var passage: SourcedPassage? {
        passages.first
    }
    var passages: [SourcedPassage] {
        policy == "completed_episodes_only" ? Array(previously.filter(\.isUsable).prefix(3)) : []
    }
    var visibleConnections: [RecallConnection] {
        guard policy == "completed_episodes_only" else { return [] }
        return Array(connections.filter { $0.context.isUsable && $0.label == "Shared episode context" }.prefix(2))
    }
}

/// `GET /api/state`, trimmed to what the Mac app uses. Unknown keys are ignored.
struct EngineState: Decodable, Equatable {
    struct Setup: Decodable, Equatable {
        let tmdbKey: Bool
        let anthropicKey: Bool
    }
    struct CurrentShow: Decodable, Equatable {
        let showId: String?
        let showName: String?
        let season: Int
        let episode: Int
    }
    struct Show: Decodable, Equatable {
        let showId: String
        let showName: String
        let totalCharacters: Int?
        let posterUrl: String?
        let season: Int?
        let episode: Int?
        let current: Bool?
    }

    let setup: Setup
    let current: CurrentShow
    let shows: [Show]
    let needsFirstRun: Bool
    /// Opt-in local storage of complete Identify display captures. Nil means disabled.
    var evalMode: Bool? = nil
    /// Settings → Watch Buddy "share only my Chrome window"; nil (older engine) means yes.
    var shareOnlyWindow: Bool? = nil
    var subtitleContext: Bool? = nil
    var subtitleAi: Bool? = nil
    var subtitleEpoch: String? = nil
}

enum EngineError: Error, Equatable {
    /// Connection refused, timed out or dropped: the engine is not answering.
    case notReachable
    /// The engine accepted the connection but did not answer in time (e.g. a cold model). Not the same as down.
    case timedOut
    /// The engine answered with a non-2xx status.
    case http(Int)
    /// The engine answered 2xx but the body was not the expected shape.
    case decoding
}
