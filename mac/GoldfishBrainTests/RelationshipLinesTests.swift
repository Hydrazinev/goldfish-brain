import XCTest
import SwiftUI
import AppKit
@testable import GoldfishBrain

/// "Wife of X; sister of Y" in one run-on sentence read badly on the card: one relationship per line.
final class RelationshipLinesTests: XCTestCase {
    func testSplitsOnSemicolonsAndCapitalises() {
        XCTAssertEqual(RelationshipLines.parse("Wife of Walter White; mother of Walter Jr.; sister of Marie Schrader"),
                       ["Wife of Walter White", "Mother of Walter Jr.", "Sister of Marie Schrader"])
    }

    func testAlsoSplitsOnNewlinesAndBullets() {
        XCTAssertEqual(RelationshipLines.parse("• Husband of Skyler\n• Partner of Jesse"),
                       ["Husband of Skyler", "Partner of Jesse"])
    }

    func testDropsEmptiesDuplicatesAndTrailingPeriods() {
        XCTAssertEqual(RelationshipLines.parse(" friend of Mike. ;; Friend of Mike ; ; boss of Saul "),
                       ["Friend of Mike", "Boss of Saul"])
    }

    func testCapsTheListSoTheCardStaysShort() {
        let many = (1...9).map { "Knows person \($0)" }.joined(separator: "; ")
        XCTAssertEqual(RelationshipLines.parse(many).count, 4)
        XCTAssertEqual(RelationshipLines.parse(many, limit: 2).count, 2)
    }

    func testNilAndBlankGiveNothing() {
        XCTAssertEqual(RelationshipLines.parse(nil), [])
        XCTAssertEqual(RelationshipLines.parse("  ; \n "), [])
    }

    func testKeepsAbbreviationsAndCasingInsideTheLine() {
        XCTAssertEqual(RelationshipLines.parse("ally of Dr. Jane Q. Public"), ["Ally of Dr. Jane Q. Public"])
    }
}

/// All passages here describe fictional fixture characters, never real show evidence.
@MainActor
final class SourcedRecallTests: XCTestCase {
    func testStoryRoleRequiresSupportedPolicyAndConfidentOrConfirmedIdentity() throws {
        let json = #"{"text":"Station doctor and guide to the newcomers.","season":1,"episode":1,"origin":"user","policy":"completed_episodes_only"}"#
        let role = try JSONDecoder().decode(StoryRole.self, from: Data(json.utf8))
        var card = fixtureCard(limited: false)
        card.storyRole = role
        XCTAssertEqual(card.reminderRole?.text, role.text)
        card.possible = true
        XCTAssertNil(card.reminderRole)
        card.possible = false
        card.identityConfirmed = true
        XCTAssertEqual(card.reminderRole, role)
        var limited = fixtureCard(limited: true)
        limited.storyRole = role
        XCTAssertNil(limited.reminderRole)
        for bad in [StoryRole(text:"Future",season:1,episode:1,origin:"user",policy:"include_future"),
                    StoryRole(text:"Untrusted",season:1,episode:1,origin:"unknown",policy:"completed_episodes_only"),
                    StoryRole(text:" ",season:1,episode:1,origin:"user",policy:"completed_episodes_only"),
                    StoryRole(text:"Doctor",season:0,episode:1,origin:"user",policy:"completed_episodes_only")] {
            card.storyRole = bad
            XCTAssertNil(card.reminderRole)
        }
    }

    func testFrontWithLongRoleAndSituationFitsAndRenders() throws {
        var card = fixtureCard(limited: false)
        card.storyRole = StoryRole(text:"Maya is the station doctor and a guide to the newcomers, helping them understand the town and their connections to one another.",
            season:1,episode:1,origin:"user",policy:"completed_episodes_only")
        card.savedNotes = savedFixture()
        let front = DossierFrontView(card:card,photo:DemoPhotos.image(for:"saul"),palette:.fallback,
            stampText:nil,stack:nil,onNext:{},onFlip:{})
        let renderer = ImageRenderer(content:front); renderer.scale = 2
        let cg = try XCTUnwrap(renderer.cgImage)
        XCTAssertLessThan(CGFloat(cg.height)/2, 800)
        let png = try XCTUnwrap(NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:]))
        try png.write(to:URL(fileURLWithPath:NSTemporaryDirectory()).appendingPathComponent("goldfish-role-front-preview.png"))
    }

    func testSavedNotesKeepProvenanceAndRejectUnknownPolicies() {
        let ai = SavedStoryNotes(relationshipSummary:nil,currentArc:"A saved reminder",lastSeenDescription:nil,
            season:1,episode:2,origin:"ai",policy:"completed_episodes_only")
        XCTAssertTrue(ai.isUsable)
        XCTAssertTrue(ai.provenance.contains("generated with AI"))
        XCTAssertTrue(ai.provenance.contains("S1E2"))
        let invalid = SavedStoryNotes(relationshipSummary:nil,currentArc:"Future event",lastSeenDescription:nil,
            season:1,episode:9,origin:"ai",policy:"include_future")
        XCTAssertFalse(invalid.isUsable)
    }

    func testStoryPreviewPrefersFilteredSituationWithoutUsingLegacyText() {
        var card = fixtureCard(limited: false)
        card.recall = SourcedRecall(previously: [passage()], connections: [],
            policy: "completed_episodes_only", status: "available")
        XCTAssertEqual(card.reminderSummary, passage().quote)
        card.savedNotes = savedFixture()
        XCTAssertEqual(card.reminderSummary, "Maya is looking for the missing bag.")
        card.recall = nil
        card.savedNotes = nil
        XCTAssertNil(card.reminderSummary, "Never display the unfiltered legacy arc or biography")
    }

    func testLimitedAndPossibleCardsNeverExposeStoryPreviews() {
        for limited in [false, true] {
            var card = fixtureCard(limited: limited)
            card.possible = !limited
            card.savedNotes = savedFixture()
            card.recall = SourcedRecall(previously: [passage()], connections: [
                .init(characterId: "alex", name: "Alex", label: "Shared episode context", context: passage())
            ], policy: "completed_episodes_only", status: "available")
            XCTAssertNil(card.reminderNotes)
            XCTAssertNil(card.reminderPassage)
            XCTAssertNil(card.reminderSummary)
            XCTAssertTrue(card.reminderConnections.isEmpty)
        }
    }

    func testUnknownSavedNotePolicyCannotBecomeAPreview() {
        var card = fixtureCard(limited: false)
        card.savedNotes = SavedStoryNotes(relationshipSummary: nil, currentArc: "Future event",
            lastSeenDescription: nil, season: 1, episode: 9, origin: "ai", policy: "include_future")
        XCTAssertNil(card.reminderSummary)
    }

    func testBackOmitsSituationAndGroupsTheRepeatedSummaryOnce() {
        var card = fixtureCard(limited: false)
        card.savedNotes = savedFixture()
        let source = passage(episode: 2)
        card.recall = SourcedRecall(previously: [source], connections: [
            .init(characterId: "alex", name: "Alex Lane", label: "Shared episode context", context: source),
            .init(characterId: "sam", name: "Sam Park", label: "Shared episode context", context: source)
        ], policy: "completed_episodes_only", status: "available", episodeContext: source)
        let content = DossierRecallContent(card: card, position: ViewingPosition(season: 1, episode: 3))
        XCTAssertFalse(content.entries.contains { $0.text == card.reminderSummary })
        XCTAssertEqual(content.entries.filter { $0.text == source.quote }.count, 1)
        XCTAssertEqual(content.entries.first { $0.source != nil }?.names, ["Alex Lane", "Sam Park"])
        XCTAssertEqual(content.title(for: content.entries[0], index: 0), "Previous episode")
        XCTAssertEqual(content.entries.count, 1, "A supported summary takes priority over an unverified AI scene cue")
    }

    func testBackRejectsUnseenHistoryAndDoesNotMislabelOlderEpisodes() {
        var card = fixtureCard(limited: false)
        card.savedNotes = savedFixture()
        card.savedNotes?.history = [
            .init(text: "Unseen event", season: 1, episode: 3, origin: "ai"),
            .init(text: "Maya opens the shop.", season: 1, episode: 1, origin: "user")
        ]
        let content = DossierRecallContent(card: card, position: ViewingPosition(season: 1, episode: 3))
        XCTAssertFalse(content.entries.contains { $0.text == "Unseen event" })
        XCTAssertEqual(content.entries.last?.episode, 1)
        let later = DossierRecallContent(card: card, position: ViewingPosition(season: 2, episode: 1))
        XCTAssertEqual(later.title(for: later.entries[0], index: 0), "Previously")
        card.possible = true
        XCTAssertTrue(DossierRecallContent(card: card, position: nil).entries.isEmpty)
    }

    func testBackDeduplicatesCasePunctuationAndFrontExcerpt() {
        var card = fixtureCard(limited: false)
        card.savedNotes = savedFixture()
        card.savedNotes?.history = [
            .init(text: "SHE LEFT THE STATION WITH ALEX!", season: 1, episode: 1, origin: "ai"),
            .init(text: "Maya is looking for the missing bag. Maya waits.", season: 1, episode: 1, origin: "ai")
        ]
        let content = DossierRecallContent(card: card, position: ViewingPosition(season: 1, episode: 3))
        XCTAssertEqual(content.entries.map(\.text), ["She left the station with Alex."])
    }

    func testOlderSourcesAreAvailableWithoutRepeatingTheSourcePreview() {
        var card = fixtureCard(limited: false)
        card.recall = SourcedRecall(previously: [passage(episode: 2), passage("Maya opens the shop.")],
            connections: [], policy: "completed_episodes_only", status: "available")
        let content = DossierRecallContent(card: card, position: ViewingPosition(season: 1, episode: 3))
        XCTAssertEqual(content.entries.map(\.text), ["Maya opens the shop."])
        XCTAssertEqual(content.title(for: content.entries[0], index: 0), "Previously")
    }

    func testAdditionalContextCanBeDisclosedWithoutTruncatingNotes() {
        var card = fixtureCard(limited: false)
        card.savedNotes = savedFixture()
        card.savedNotes?.history = [
            .init(text: String(repeating: "Earlier detail ", count: 60), season: 1, episode: 1, origin: "ai"),
            .init(text: "A separate older event.", season: 1, episode: 1, origin: "user")
        ]
        let content = DossierRecallContent(card: card, position: ViewingPosition(season: 1, episode: 3))
        XCTAssertEqual(content.primary.count, 1)
        XCTAssertEqual(content.entries.count, 3)
        XCTAssertTrue(content.hasMore)
    }

    func testEpisodeRecapComesBeforeDialogueAndOlderNotes() {
        var card = fixtureCard(limited: false)
        card.savedNotes = SavedStoryNotes(relationshipSummary:nil,currentArc:"Maya searches the station.",
            lastSeenDescription:"Told Alex, 'Be careful.'",season:1,episode:2,origin:"ai",policy:"completed_episodes_only")
        card.savedNotes?.history=[.init(text:"Said, 'I have a plan.'",season:1,episode:1,origin:"ai")]
        let recap=passage("Maya returns to the station to recover the bag. Alex waits outside while the shop stays closed.",episode:2)
        card.recall=SourcedRecall(previously:[],connections:[],policy:"completed_episodes_only",status:"available",episodeContext:recap)
        let content=DossierRecallContent(card:card,position:ViewingPosition(season:1,episode:3))
        XCTAssertEqual(content.entries.count,1)
        XCTAssertEqual(content.entries.first?.text,recap.quote)
        XCTAssertEqual(content.entries.first?.isEpisodeRecap,true)
        XCTAssertEqual(content.title(for:content.entries[0],index:0),"Previous episode")
        card.possible=true
        XCTAssertNil(card.reminderEpisodeRecap)
        XCTAssertTrue(DossierRecallContent(card:card,position:nil).entries.isEmpty)
    }

    func testFullEpisodeContextIsNotDiscardedWhenItAddsToTheFrontSummary() {
        var card=fixtureCard(limited:false)
        card.savedNotes=savedFixture()
        let recap=passage("Maya is looking for the missing bag. Alex searches the shop while Maya questions the station owner.",episode:2)
        card.recall=SourcedRecall(previously:[],connections:[],policy:"completed_episodes_only",status:"available",episodeContext:recap)
        let content=DossierRecallContent(card:card,position:ViewingPosition(season:1,episode:3))
        XCTAssertEqual(content.entries.first?.text,recap.quote)
        card.recall=SourcedRecall(previously:[],connections:[],policy:"include_future",status:"available",episodeContext:recap)
        XCTAssertNil(card.reminderEpisodeRecap)
    }

    private func fixtureCard(limited: Bool) -> CharacterCard {
        CharacterCard(characterId: "maya", name: "Maya Reed", actor: "Avery Lane", role: nil, confidence: 0.9,
            status: nil, arcType: nil, firstSeenSeason: nil, firstSeenEpisode: nil,
            lastSeenSeason: nil, lastSeenEpisode: nil, relationshipSummary: "Unfiltered biography",
            currentArc: "Unfiltered future arc", lastSeenDescription: "Unfiltered scene",
            importanceRank: nil, limited: limited)
    }

    private func savedFixture() -> SavedStoryNotes {
        SavedStoryNotes(relationshipSummary: nil, currentArc: "Maya is looking for the missing bag.",
            lastSeenDescription: "She left the station with Alex.", season: 1, episode: 2,
            origin: "ai", policy: "completed_episodes_only")
    }

    func testCorrectFeedbackRowAndSavedFallbackRender() throws {
        var card=CharacterCard(characterId:"maya",name:"Maya Reed",actor:nil,role:nil,confidence:0.9,status:nil,
            arcType:nil,firstSeenSeason:nil,firstSeenEpisode:nil,lastSeenSeason:nil,lastSeenEpisode:nil,
            relationshipSummary:nil,currentArc:nil,lastSeenDescription:nil,importanceRank:nil,limited:false)
        card.savedNotes=SavedStoryNotes(relationshipSummary:nil,currentArc:"Maya is looking for the missing bag.",
            lastSeenDescription:"She left the station with Alex.",season:1,episode:2,origin:"ai",policy:"completed_episodes_only")
        let view=DossierBackView(card:card,palette:.fallback,stack:nil,
            position:ViewingPosition(season:1,episode:3),onNext:{},onFlip:{})
        let renderer=ImageRenderer(content:view);renderer.scale=2
        let cg=try XCTUnwrap(renderer.cgImage)
        XCTAssertLessThan(CGFloat(cg.height)/2,800)
        let png=try XCTUnwrap(NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:]))
        try png.write(to:URL(fileURLWithPath:NSTemporaryDirectory()).appendingPathComponent("goldfish-labelled-fallback-preview.png"))
        let front = DossierFrontView(card: card, photo: DemoPhotos.image(for: "saul"), palette: .fallback,
            stampText: nil, stack: nil, onNext: {}, onFlip: {})
        let frontRenderer = ImageRenderer(content: front); frontRenderer.scale = 2
        let frontCG = try XCTUnwrap(frontRenderer.cgImage)
        XCTAssertLessThan(CGFloat(frontCG.height)/2, 800)
        let frontPNG = try XCTUnwrap(NSBitmapImageRep(cgImage: frontCG).representation(using: .png, properties: [:]))
        try frontPNG.write(to: URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("goldfish-story-front-preview.png"))
    }
    private func passage(_ text: String = "Maya and Alex recover the bag at the station.", episode: Int = 1,
                         url: String? = nil) -> SourcedPassage {
        .init(quote: text, season: 1, episode: episode,
              sourceUrl: url ?? "https://www.themoviedb.org/tv/123/season/1/episode/\(episode)",
              sourceLabel: "TMDB episode summary", sourceSha256: String(repeating: "a", count: 64))
    }

    func testSourceLinksRejectForeignHostsAndWrongEpisodes() {
        XCTAssertNotNil(passage().validatedURL)
        XCTAssertNil(passage(url: "https://evil.example/tv/123/season/1/episode/1").validatedURL)
        XCTAssertNil(passage(url: "https://www.themoviedb.org/tv/123/season/1/episode/9").validatedURL)
    }

    func testUnsupportedPoliciesAndInferredRelationshipsAreHidden() {
        let link = RecallConnection(characterId: "alex", name: "Alex", label: "brother", context: passage())
        XCTAssertTrue(SourcedRecall(previously: [passage()], connections: [link], policy: "completed_episodes_only", status: "available").visibleConnections.isEmpty)
        XCTAssertNil(SourcedRecall(previously: [passage()], connections: [], policy: "include_future", status: "available").passage)
    }

    func testSnakeCasePayloadDecodesWithLegacyFieldsMissing() throws {
        let object: [String: Any] = ["character_id":"maya","name":"Maya Reed","confidence":0.9,
            "recall":["previously":[["quote":"Maya arrives.","season":1,"episode":1,
                "source_url":"https://www.themoviedb.org/tv/123/season/1/episode/1",
                "source_label":"TMDB episode summary","source_sha256":String(repeating:"a",count:64)]],
                "connections":[],"policy":"completed_episodes_only","status":"available"]]
        let decoder=JSONDecoder();decoder.keyDecodingStrategy = .convertFromSnakeCase
        let card=try decoder.decode(CharacterCard.self,from:JSONSerialization.data(withJSONObject:object))
        XCTAssertEqual(card.recall?.passage?.quote,"Maya arrives.")
        XCTAssertNil(card.relationshipSummary)
    }

    func testSourcedCardRendersWithinReadableHeight() throws {
        var card=CharacterCard(characterId:"maya",name:"Maya Reed",actor:nil,role:nil,confidence:0.9,
            status:nil,arcType:nil,firstSeenSeason:nil,firstSeenEpisode:nil,lastSeenSeason:nil,lastSeenEpisode:nil,
            relationshipSummary:"This old claim has no evidence",currentArc:nil,lastSeenDescription:nil,
            importanceRank:nil,limited:false)
        let source=passage("Maya returns to the station to recover the missing bag. Alex waits outside while the shop remains closed.",episode:2)
        card.recall=SourcedRecall(previously:[source],connections:[.init(characterId:"alex",name:"Alex Lane",
            label:"Shared episode context",context:source)],policy:"completed_episodes_only",status:"available",episodeContext:source)
        card.savedNotes=savedFixture()
        card.savedNotes?.history=[.init(text:"Maya opens the shop before visiting the station.",season:1,episode:1,origin:"user")]
        let view=DossierBackView(card:card,palette:.fallback,stack:nil,
            position:ViewingPosition(season:1,episode:3),onNext:{},onFlip:{})
        let renderer=ImageRenderer(content:view);renderer.scale=2
        let cg=try XCTUnwrap(renderer.cgImage)
        XCTAssertLessThan(CGFloat(cg.height)/2,800)
        let png=try XCTUnwrap(NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:]))
        let target=URL(fileURLWithPath:NSTemporaryDirectory()).appendingPathComponent("goldfish-recall-fictional-preview.png")
        try png.write(to:target)
    }
}
