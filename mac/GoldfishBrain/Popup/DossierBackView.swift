import SwiftUI
import AppKit

/// A small, deduplicated reading list from episode-bounded engine fields only.
struct DossierRecallContent {
    struct Entry: Identifiable {
        let text: String
        let season: Int
        let episode: Int
        let provenance: String
        let source: SourcedPassage?
        let names: [String]
        var isEpisodeRecap = false
        var time: Double? = nil
        var id: String { "\(season)-\(episode)-\(text)" }
        var citation: String {
            let code = "S\(season)E\(episode)"
            guard let time else { return code }
            return code + " · " + String(format: "%d:%02d", Int(time)/60, Int(time)%60)
        }
    }
    let entries: [Entry]
    let position: ViewingPosition?

    init(card: CharacterCard, position: ViewingPosition?) {
        self.position = position
        var candidates: [Entry] = []
        for event in card.reminderTimeline {
            candidates.append(Entry(text: event.text, season: event.season, episode: event.episode,
                provenance: "Verified event at \(event.citation).", source: nil, names: [], time: event.revealAt))
        }
        let hasSource = card.reminderEpisodeRecap != nil || !card.reminderPassages.isEmpty
        if let notes = card.reminderNotes {
            if notes.origin == "user" || !hasSource,
               let scene = notes.lastSeenDescription, !Self.isDialogue(scene), let s = notes.season, let e = notes.episode {
                candidates.append(Entry(text: scene, season: s, episode: e, provenance: notes.provenance,
                    source: nil, names: []))
            }
            for moment in notes.history ?? [] where moment.isUsable && !Self.isDialogue(moment.text)
                && (moment.origin == "user" || !hasSource) {
                let provenance = moment.origin == "user" ? "Your saved note." : "Saved note generated with AI; may be inaccurate."
                candidates.append(Entry(text: moment.text, season: moment.season, episode: moment.episode,
                    provenance: provenance, source: nil, names: []))
            }
        }
        if let recap = card.reminderEpisodeRecap {
            let names = Array(Set(card.reminderConnections.filter { $0.context == recap }.map(\.name))).sorted()
            candidates.append(Entry(text: recap.quote, season: recap.season, episode: recap.episode,
                provenance: "Episode-wide recap, not solely about this character. External source pages may contain spoilers.",
                source: recap, names: names, isEpisodeRecap: true))
        }
        var sources = card.reminderPassages
        for connection in card.reminderConnections where !sources.contains(connection.context) {
            sources.append(connection.context)
        }
        for source in sources {
            let names = Array(Set(card.reminderConnections.filter { $0.context == source }.map(\.name))).sorted()
            candidates.append(Entry(text: source.quote, season: source.season, episode: source.episode,
                provenance: "Episode-summary excerpt. External source pages may contain spoilers.",
                source: source, names: names))
        }
        // Stable order puts the most recent saved scene first within an episode.
        candidates = candidates.enumerated().sorted {
            let a = $0.element, b = $1.element
            if a.isEpisodeRecap != b.isEpisodeRecap { return a.isEpisodeRecap }
            if a.season != b.season { return a.season > b.season }
            if a.episode != b.episode { return a.episode > b.episode }
            return $0.offset < $1.offset
        }.map(\.element)
        var seen = [card.reminderSummary].compactMap { $0 }.map(Self.key).filter { !$0.isEmpty }
        var result: [Entry] = []
        for candidate in candidates {
            guard candidate.season > 0, candidate.episode > 0 else { continue }
            if let position {
                let at = (candidate.season,candidate.episode), now = (position.season,position.episode)
                if at > now { continue }
                if at == now {
                    guard let time = candidate.time, let cursor = position.playback?.seconds, time <= cursor else { continue }
                }
            }
            let key = Self.key(candidate.text)
            guard !key.isEmpty, !seen.contains(where: { Self.duplicates(key, $0) }) else { continue }
            seen.append(key)
            result.append(candidate)
            if result.count == 4 { break }
        }
        entries = result
    }

    /// Ignore punctuation/case/spacing; also reject excerpts already contained in a longer paragraph.
    private static func key(_ text: String) -> String {
        text.lowercased().components(separatedBy: CharacterSet.alphanumerics.inverted)
            .filter { !$0.isEmpty }.joined(separator: " ")
    }
    private static func isDialogue(_ text: String) -> Bool {
        text.range(of: #"["“”]|(?:^|[\s,:])['‘].{2,}['’](?:$|[\s.!?,])|^\s*(?:said|says|told|tells|asked|asks|replied|exclaimed|shouted|whispered)\b"#,
                   options: .regularExpression.union(.caseInsensitive)) != nil
    }
    private static func duplicates(_ a: String, _ b: String) -> Bool {
        if a == b { return true }
        let short = a.count < b.count ? a : b
        let long = a.count < b.count ? b : a
        // A fuller recap may legitimately add substantial context around the short front summary.
        if a.count > b.count && a.split(separator: " ").count - b.split(separator: " ").count >= 6 { return false }
        return short.split(separator: " ").count >= 6 && (" " + long + " ").contains(" " + short + " ")
    }
    var primary: [Entry] {
        guard let first = entries.first else { return [] }
        guard entries.count > 1,
              (first.text + " " + entries[1].text).split(whereSeparator: \.isWhitespace).count <= 100 else { return [first] }
        return Array(entries.prefix(2))
    }
    var hasMore: Bool { entries.count > primary.count }
    func title(for entry: Entry, index: Int) -> String {
        if entry.time != nil, let position,
           (entry.season,entry.episode) == (position.season,position.episode) { return "Earlier this episode" }
        if index > 0 {
            guard let first = entries.first else { return "Saved context" }
            if (entry.season,entry.episode) == (first.season,first.episode) { return "Episode context" }
            return (entry.season,entry.episode) < (first.season,first.episode) ? "Earlier context" : "Saved context"
        }
        if let position, entry.season == position.season, entry.episode == position.episode - 1 {
            return "Previous episode"
        }
        return "Previously"
    }
}

/// Trial back: useful past events, distinct from the situation shown with the photo.
struct DossierBackView: View {
    let card: CharacterCard
    let palette: ArtworkPalette
    let stack: StackPosition?
    var position: ViewingPosition? = nil
    var feedbackThanks = false
    var onWrong: () -> Void = {}
    var onMissed: () -> Void = {}
    var onCorrect: () -> Void = {}
    var feedbackNotice: String? = nil
    let onNext: () -> Void
    let onFlip: () -> Void
    @State private var expanded = false

    private var content: DossierRecallContent { DossierRecallContent(card: card, position: position) }
    // Retained for compatibility with the older episode-boundary callers.
    static func sectionTitle(asOf: String?) -> String { asOf == "start" ? "As of start of episode" : "Previously" }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            DossierHeader(title: "Remember the story", stack: stack, onNext: onNext)
            VStack(alignment: .leading, spacing: 14) {
                Text(card.name).font(DossierTheme.serif(20)).foregroundStyle(DossierTheme.ink)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                    .onTapGesture(perform: onFlip)
                DossierRule()
                    .contentShape(Rectangle())
                    .onTapGesture(perform: onFlip)
                if content.entries.isEmpty {
                    Text("No additional episode notes yet.")
                        .font(DossierTheme.typewriter(13.5)).foregroundStyle(DossierTheme.label)
                        .fixedSize(horizontal: false, vertical: true)
                        .contentShape(Rectangle())
                        .onTapGesture(perform: onFlip)
                } else {
                    if expanded {
                        ScrollView {
                            entries(content.entries)
                                .padding(.trailing, 8)
                        }
                        .frame(height: 320)
                    } else {
                        entries(content.primary)
                    }
                    if content.hasMore {
                        Button(expanded ? "Less context" : "More context (\(content.entries.count - content.primary.count))") {
                            expanded.toggle()
                        }
                        .font(DossierTheme.typewriter(12, .bold))
                        .foregroundStyle(DossierTheme.stampRed)
                        .buttonStyle(.plain)
                        .accessibilityHint(expanded ? "Collapses earlier notes" : "Shows the remaining earlier notes")
                    }
                }
                if let titles = card.alsoIn, !titles.isEmpty {
                    DossierRule()
                    DisclosureGroup {
                        VStack(alignment: .leading, spacing: 5) {
                            ForEach(Array(titles.prefix(3)), id: \.self) { title in
                                Text(title).font(DossierTheme.typewriter(12.5)).foregroundStyle(DossierTheme.ink)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        .padding(.top, 5)
                    } label: {
                        DossierLabel("Also in")
                    }
                    .tint(DossierTheme.label)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityAction(named: "Turn over", onFlip)
            DossierFeedbackRow(thanks: feedbackThanks, onWrong: onWrong, onMissed: onMissed,
                               onCorrect: onCorrect, notice: feedbackNotice)
        }
        .padding(.init(top: 18, leading: 18, bottom: 14, trailing: 18))
        .frame(width: DossierLayout.cardWidth)
        .background(DossierPaper())
    }

    private func entries(_ list: [DossierRecallContent.Entry]) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            ForEach(Array(list.enumerated()), id: \.element.id) { index, entry in
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        DossierHeading(text: content.title(for: entry, index: index))
                        Spacer(minLength: 4)
                        DossierTag(text: entry.citation)
                    }
                    if entry.isEpisodeRecap {
                        Text("Episode recap").font(DossierTheme.typewriter(11)).foregroundStyle(DossierTheme.label)
                    }
                    Text(entry.text.trimmingCharacters(in: .whitespacesAndNewlines))
                        .font(DossierTheme.typewriter(13.5)).lineSpacing(3)
                        .foregroundStyle(DossierTheme.ink)
                        .fixedSize(horizontal: false, vertical: true)
                    if !entry.names.isEmpty {
                        Text("Also named: " + entry.names.joined(separator: " · "))
                            .font(DossierTheme.typewriter(11.5)).foregroundStyle(DossierTheme.label)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .help(entry.provenance)
                .contextMenu {
                    if let url = entry.source?.validatedURL {
                        Button("View episode source…") { NSWorkspace.shared.open(url) }
                    }
                }
                .accessibilityElement(children: .contain)
                .accessibilityHint(entry.provenance)
            }
        }
        // Only the reading surface flips. Disclosure, stack and feedback controls keep their own taps.
        .contentShape(Rectangle())
        .onTapGesture(perform: onFlip)
        .accessibilityAction(named: "Turn over", onFlip)
    }
}
