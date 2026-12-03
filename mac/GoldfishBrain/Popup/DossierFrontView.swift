import SwiftUI
import AppKit

/// Front of a character card (dossier page): polaroid, name, "played by", status pill, red "seen" stamp and match bar.
/// Pure rendering of a `CharacterCard`; every action comes in as a closure.
struct DossierFrontView: View {
    static let limitedHint = "No supported story notes are available for this character at this viewing position yet."
    static let possibleHint = "Possible match — not sure. Story details are hidden until the match is confident."
    static let confirmedLimitedHint = "Identity confirmed. No spoiler-safe notes are available at this position yet."

    let card: CharacterCard
    let photo: NSImage?
    let palette: ArtworkPalette
    let stampText: String?
    let stack: StackPosition?
    /// "Spoiler-safe up to S3E7" (nil when the viewing position is not known).
    var safeCaption: String? = nil
    var feedbackThanks = false
    var onWrong: () -> Void = {}
    var onMissed: () -> Void = {}
    var onCorrect: () -> Void = {}
    var feedbackNotice: String? = nil
    let onNext: () -> Void
    let onFlip: () -> Void

    private var isLimited: Bool { card.limited == true }
    private var isPossible: Bool { card.possible == true }
    private var limitedMessage: String {
        card.identityConfirmed == true ? Self.confirmedLimitedHint : (isPossible ? Self.possibleHint : Self.limitedHint)
    }
    private var percent: Int { Int((min(max(card.confidence, 0), 1) * 100).rounded()) }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            DossierHeader(title: "Character file", stack: stack, onNext: onNext)
            DossierRule()

            VStack(spacing: 12) {
                DossierPhoto(name: card.name, photo: photo, palette: palette)
                    .frame(maxWidth: .infinity)
                    .overlay(alignment: .topTrailing) {
                        if !isLimited, let stampText {
                            DossierStamp(text: stampText).offset(x: 6, y: 16)
                        }
                    }
                    .padding(.top, 6)

                VStack(spacing: 5) {
                    Text(card.name)
                        .font(DossierTheme.serif(25))
                        .foregroundStyle(DossierTheme.ink)
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                    if let actor = card.actor, !actor.isEmpty {
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            DossierLabel("Played by")
                            Text(actor)
                                .font(DossierTheme.typewriter(13, .bold))
                                .foregroundStyle(DossierTheme.ink)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .frame(maxWidth: .infinity)

                if isLimited {
                    Text(limitedMessage)
                        .font(DossierTheme.typewriter(12.5))
                        .foregroundStyle(DossierTheme.ink)
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    if card.identityConfirmed == true {
                        DossierPill(text: "Confirmed by you", palette: palette)
                    }
                    if let role = card.reminderRole {
                        VStack(alignment: .leading, spacing: 6) {
                            DossierHeading(text: "Role in the story")
                            Text(role.text)
                                .font(DossierTheme.typewriter(13.5))
                                .lineSpacing(3)
                                .foregroundStyle(DossierTheme.ink)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .help(role.provenance)
                    }
                    if let summary = card.reminderSummary {
                        VStack(alignment: .leading, spacing: 6) {
                            DossierHeading(text: card.summaryIsCurrentSituation ? "Current situation" : "Previously")
                            Text(summary)
                                .font(DossierTheme.typewriter(13.5))
                                .lineSpacing(3)
                                .foregroundStyle(DossierTheme.ink)
                                .lineLimit(3)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .help(card.summaryProvenance)
                    } else {
                        Text(card.notesStatus ?? "No supported scene note is available at this position yet.")
                            .font(DossierTheme.typewriter(11.5))
                            .foregroundStyle(DossierTheme.label)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    DossierMatchBar(percent: percent)
                }
            }
            .contentShape(Rectangle())
            .onTapGesture { if !isLimited { onFlip() } }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(accessibilityDescription)
            .accessibilityAddTraits(isLimited ? [] : .isButton)
            .accessibilityHint(isLimited ? "" : "Turns the card over to show story notes")
            .accessibilityAction { if !isLimited { onFlip() } }

            HStack(alignment: .firstTextBaseline) {
                if let safeCaption { DossierSafeCaption(text: safeCaption) }
                Spacer(minLength: 8)
                if !isLimited {
                    DossierLabel(DossierRecallContent(card: card, position: nil).entries.isEmpty
                        ? "Turn over →" : "Previous events →").accessibilityHidden(true)
                }
            }
            DossierFeedbackRow(thanks: feedbackThanks, onWrong: onWrong, onMissed: onMissed,
                               onCorrect: onCorrect, notice: feedbackNotice)
        }
        .padding(.init(top: 18, leading: 18, bottom: 14, trailing: 18))
        .frame(width: DossierLayout.cardWidth)
        .background(DossierPaper())
    }

    private var accessibilityDescription: String {
        var parts = [card.name]
        if let actor = card.actor, !actor.isEmpty { parts.append("played by \(actor)") }
        if isLimited { parts.append(limitedMessage) } else {
            if card.identityConfirmed == true { parts.append("Identity confirmed by you") }
            parts.append(DossierMatchBar.accessibilityText(percent: percent))
            if let stampText { parts.append(stampText.lowercased()) }
            if let role = card.reminderRole { parts.append("Role in the story: \(role.text)") }
            if let summary = card.reminderSummary { parts.append(summary) }
        }
        return parts.joined(separator: ", ")
    }
}
