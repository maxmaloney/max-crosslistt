import XCTest
@testable import MaxCrosslist

/// The JSON files in Fixtures/ are real responses captured from the server's own test run,
/// so these tests fail if the app and server ever disagree about the data format.
final class MaxCrosslistTests: XCTestCase {
    private func fixture<T: Decodable>(_ name: String, as type: T.Type) throws -> T {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: name, withExtension: "json"))
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(T.self, from: Data(contentsOf: url))
    }

    func testDecodesInventory() throws {
        let item = try XCTUnwrap(fixture("items", as: ItemList.self).items.first)
        XCTAssertEqual(item.status, "sold")
        XCTAssertEqual(item.brand, "Harley Davidson")
        XCTAssertEqual(item.photos?.count, 2)
        XCTAssertEqual(item.listing(.ebay)?.state, "sold")
        XCTAssertEqual(item.listing(.depop)?.state, "ended")
        XCTAssertEqual(item.profit?.estimated, false)
        XCTAssertNotNil(item.analysis?.attribute("tagged_size")?.value)
        XCTAssertEqual(item.measurements?.values?.first?.name, "Pit to Pit")
        XCTAssertNotNil(item.pricing?.recommendation(.depop))
    }

    func testRenderedListingsFollowTheFormattingRules() throws {
        let item = try XCTUnwrap(fixture("items", as: ItemList.self).items.first)
        let ebay = try XCTUnwrap(item.rendered?.ebay)
        let depop = try XCTUnwrap(item.rendered?.depop)
        XCTAssertLessThanOrEqual(ebay.title.count, 80)
        XCTAssertTrue(ebay.description.contains("Measurements:\nPit to Pit: 24\"\nLength: 29.5\""))
        XCTAssertFalse(ebay.description.contains("#"))
        let lines = depop.description.components(separatedBy: "\n")
        XCTAssertEqual(lines[1], "Pit to Pit: 24\"")
        XCTAssertEqual(lines.last?.split(separator: " ").count, 5)
        XCTAssertLessThanOrEqual(depop.description.count, 1000)
    }

    func testDecodesPublishDashboardAndIntegrations() throws {
        let publish = try fixture("publish", as: PublishResponse.self)
        XCTAssertEqual(publish.results.map(\.ok), [true, true])
        let dashboard = try fixture("dashboard", as: Dashboard.self)
        XCTAssertEqual(dashboard.soldCount, 1)
        XCTAssertEqual(dashboard.byPlatform.first?.marketplace, "ebay")
        let integrations = try fixture("integrations", as: IntegrationsResponse.self)
        XCTAssertEqual(integrations.integrations.count, 2)
    }

    func testNumberFormattingMatchesServer() {
        XCTAssertEqual(Fmt.number(24), "24")
        XCTAssertEqual(Fmt.number(22.5), "22.5")
        XCTAssertEqual(Fmt.number(21.25), "21.25")
        XCTAssertEqual(Fmt.parseNumber("22,5"), 22.5)
        XCTAssertNil(Fmt.parseNumber("abc"))
        XCTAssertNil(Fmt.parseNumber("-3"))
        XCTAssertNil(Fmt.parseNumber("0"))
    }

    func testSnakeCaseHelpers() {
        XCTAssertEqual("tagged_size".snakeToCamel, "taggedSize")
        XCTAssertEqual("country_of_manufacture".titleFromSnake, "Country Of Manufacture")
    }

    func testDateRangeBounds() {
        let (from, to) = DateRange.all.bounds(customFrom: Date(), customTo: Date())
        XCTAssertNil(from)
        XCTAssertNil(to)
        XCTAssertNotNil(DateRange.week.bounds(customFrom: Date(), customTo: Date()).0)
    }
}
