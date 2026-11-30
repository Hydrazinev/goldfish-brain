import SwiftUI
import AppKit

/// Memory cues quote stored episode evidence. Legacy notes remain editable in Library.
struct DossierBackView: View {
    let card: CharacterCard
    let palette: ArtworkPalette
    let stack: StackPosition?
    var feedbackThanks = false
    var onWrong: () -> Void = {}
    var onMissed: () -> Void = {}
    let onNext: () -> Void
    let onFlip: () -> Void

    private var passage: SourcedPassage? { card.recall?.passage }
    private var connections: [RecallConnection] { card.recall?.visibleConnections ?? [] }
    static func sectionTitle(asOf: String?) -> String { asOf == "start" ? "As of start of episode" : "Previously" }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            DossierHeader(title: "Remember them?", stack: stack, onNext: onNext)
            VStack(alignment: .leading, spacing: 12) {
                Text(card.name).font(DossierTheme.serif(20)).foregroundStyle(DossierTheme.ink)
                    .fixedSize(horizontal: false, vertical: true)
                DossierRule()
                if let passage {
                    VStack(alignment: .leading, spacing: 6) {
                        DossierLabel("Previously")
                        evidence(passage)
                    }
                } else {
                    Text("No supported reminder before this episode yet.")
                        .font(DossierTheme.typewriter(12.5)).foregroundStyle(DossierTheme.ink)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !connections.isEmpty {
                    DossierRule()
                    VStack(alignment: .leading, spacing: 9) {
                        DossierLabel("Connections")
                        ForEach(connections) { connection in
                            VStack(alignment: .leading, spacing: 4) {
                                Text(connection.name).font(DossierTheme.typewriter(13, .bold))
                                    .foregroundStyle(DossierTheme.ink)
                                if connection.context == passage {
                                    Text("Named in the episode context above.")
                                        .font(DossierTheme.typewriter(11)).foregroundStyle(DossierTheme.label)
                                } else {
                                    evidence(connection.context)
                                }
                            }
                            .accessibilityElement(children: .contain)
                        }
                    }
                }
                DossierRule()
                Text("Episode summaries only. Your saved notes are in Library.")
                    .font(DossierTheme.typewriter(10.5)).foregroundStyle(DossierTheme.label)
                    .fixedSize(horizontal: false, vertical: true)
                if let titles = card.alsoIn, !titles.isEmpty {
                    DossierRule()
                    VStack(alignment: .leading, spacing: 5) {
                        DossierLabel("Also in")
                        ForEach(Array(titles.prefix(3)), id: \.self) { title in
                            Text(title).font(DossierTheme.typewriter(11.5)).foregroundStyle(DossierTheme.ink)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
            .onTapGesture(perform: onFlip)
            .accessibilityAction(named: "Turn over", onFlip)
            DossierFeedbackRow(thanks: feedbackThanks, onWrong: onWrong, onMissed: onMissed)
        }
        .padding(.init(top: 18, leading: 18, bottom: 14, trailing: 18))
        .frame(width: DossierLayout.cardWidth)
        .background(DossierPaper())
    }

    private func evidence(_ source: SourcedPassage) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text("“\(source.quote)”").font(DossierTheme.typewriter(12.5))
                .foregroundStyle(DossierTheme.ink).lineLimit(6)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel(source.quote)
            if let url = source.validatedURL {
                Button { NSWorkspace.shared.open(url) } label: {
                    Text("TMDB · \(source.citation) ↗")
                        .font(DossierTheme.typewriter(10.5)).foregroundStyle(DossierTheme.stampRed)
                }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Open TMDB episode source for \(source.citation)")
            }
        }
    }
}
