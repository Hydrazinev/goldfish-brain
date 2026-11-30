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
    /// "start" when the story text describes the start of this episode (no playback progress was sent).
    var asOf: String? = nil
    /// The actor's other well-known work ("Better Call Saul (2015)"); empty or absent until the engine has cached it.
    var alsoIn: [String]? = nil
    /// Exact episode-summary passages, selected only from completed episodes.
    var recall: SourcedRecall? = nil

    var id: String { characterId }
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
    var passage: SourcedPassage? {
        policy == "completed_episodes_only" ? previously.first(where: \.isUsable) : nil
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
