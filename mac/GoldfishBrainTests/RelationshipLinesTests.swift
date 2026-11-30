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
        let source=passage()
        card.recall=SourcedRecall(previously:[source],connections:[.init(characterId:"alex",name:"Alex Lane",
            label:"Shared episode context",context:source)],policy:"completed_episodes_only",status:"available")
        let view=DossierBackView(card:card,palette:.fallback,stack:nil,onNext:{},onFlip:{})
        let renderer=ImageRenderer(content:view);renderer.scale=2
        let cg=try XCTUnwrap(renderer.cgImage)
        XCTAssertLessThan(CGFloat(cg.height)/2,800)
        let png=try XCTUnwrap(NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:]))
        let target=URL(fileURLWithPath:NSTemporaryDirectory()).appendingPathComponent("goldfish-recall-fictional-preview.png")
        try png.write(to:target)
    }
}
