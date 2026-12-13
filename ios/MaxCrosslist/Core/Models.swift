import Foundation

// All server JSON is decoded with `.convertFromSnakeCase`, so property names here are the
// camelCase form of the backend's snake_case fields. Almost everything is optional on purpose:
// a new or missing field must never make the whole inventory fail to load.

enum Marketplace: String, CaseIterable, Identifiable, Codable {
    case ebay, depop
    var id: String { rawValue }
    var name: String { self == .ebay ? "eBay" : "Depop" }
}

struct Photo: Codable, Identifiable, Hashable {
    let id: String
    let url: URL
    var position: Int?
    var width: Int?
    var height: Int?
}

struct Attr: Codable, Hashable {
    var value: String?
    var confidence: String?
    var evidence: String?

    var isUncertain: Bool { value == nil || confidence == "low" || confidence == "unknown" }
}

struct Flaw: Codable, Hashable {
    var description: String
    var location: String?
    var photoIndex: Int?
}

struct TapeReading: Codable, Hashable {
    var field: String
    var inches: Double
    var photoIndex: Int?
}

struct AnalysisQuestion: Codable, Hashable {
    var field: String
    var question: String
}

struct Analysis: Codable {
    var shortName: String?
    var isClothing: Bool?
    var measurementKind: String?
    var attributes: [String: Attr]?
    var vintageCharacteristics: [String]?
    var graphics: [String]?
    var tagDetails: [String]?
    var manufacturingDetails: [String]?
    var flaws: [Flaw]?
    var tapeMeasurements: [TapeReading]?
    var questions: [AnalysisQuestion]?
    var coverPhotoIndex: Int?

    /// Server field names, in display order.
    static let attributeOrder = ["brand", "item_type", "product_name", "model", "tagged_size", "color", "material",
                                 "condition", "era", "gender", "style", "rarity", "country_of_manufacture"]

    /// Attribute lookup that works whether or not the decoder camel-cased dictionary keys.
    func attribute(_ serverKey: String) -> Attr? {
        attributes?[serverKey] ?? attributes?[serverKey.snakeToCamel]
    }
}

struct TemplateField: Codable, Hashable {
    var name: String
    var required: Bool
}

struct MeasurementValue: Codable, Hashable {
    var name: String
    var value: Double
}

struct Measurements: Codable, Hashable {
    var skipped: Bool
    var unit: String?
    var values: [MeasurementValue]?
}

struct EbayDraft: Codable {
    var title: String?
    var description: String?
    var condition: String?
    var conditionNote: String?
    var categoryId: String?
    var categoryName: String?
    var aspects: [String: String]?
    var price: Double?
    var priceSource: String?
}

struct DepopDraft: Codable {
    var title: String?
    var body: String?
    var hashtags: [String]?
    var department: String?
    var productType: String?
    var productTypeResolved: Bool?
    var condition: String?
    var colour: [String]?
    var style: [String]?
    var age: [String]?
    var source: [String]?
    var sizeSetId: Int?
    var sizeId: Int?
    var price: Double?
    var priceSource: String?
}

struct ListingRecord: Codable, Hashable, Identifiable {
    var marketplace: String
    var state: String
    var mode: String?
    var externalId: String?
    var url: String?
    var error: String?
    var price: Double?
    var updatedAt: String?
    var id: String { marketplace }

    var isLive: Bool { state == "active" || state == "publishing" || state == "delist_failed" }
}

struct RenderedText: Codable, Hashable {
    var title: String
    var description: String
}

struct Rendered: Codable {
    var ebay: RenderedText?
    var depop: RenderedText?
}

struct Profit: Codable, Hashable {
    var amount: Double
    var estimated: Bool
    var fees: Double?
    var shipping: Double?
    var cost: Double?
}

struct Comp: Codable, Hashable, Identifiable {
    var title: String?
    var price: Double
    var currency: String?
    var url: String?
    var condition: String?
    var soldAt: String?
    var source: String?
    var kind: String?
    var match: String?
    var brand: String?
    var id: String { (url ?? "") + (title ?? "") + String(price) + (soldAt ?? "") }
}

struct PriceTiers: Codable, Hashable {
    var quick: Double
    var market: Double
    var max: Double
}

struct Recommendation: Codable, Hashable {
    var quick: Double
    var market: Double
    var max: Double
    var basis: String?
    var verified: Bool?
    var estimatedFees: PriceTiers?
    var estimatedProfit: PriceTiers?
}

struct AIEstimate: Codable, Hashable {
    var low: Double
    var typical: Double
    var high: Double
    var confidence: String?
    var reasoning: String?
    var label: String?
}

struct DepopPricing: Codable, Hashable {
    var low: Double
    var balanced: Double
    var high: Double
    var similarSold: [Comp]?
}

struct PricingStats: Codable, Hashable {
    var soldCount: Int?
    var exactSoldCount: Int?
    var soldAverage: Double?
    var soldMedian: Double?
    var activeCount: Int?
    var activeMedian: Double?
    var trend: String?
    var rarity: String?
}

struct PricingLinks: Codable, Hashable {
    var ebaySoldSearch: String?
    var ebayActiveSearch: String?
    var depopSearch: String?
}

struct Pricing: Codable {
    var query: String?
    var currency: String?
    var basis: String?
    var soldComps: [Comp]?
    var activeComps: [Comp]?
    var depop: DepopPricing?
    var aiEstimate: AIEstimate?
    var stats: PricingStats?
    var recommended: [String: Recommendation?]?
    var links: PricingLinks?
    var notes: [String]?

    func recommendation(_ mp: Marketplace) -> Recommendation? { recommended?[mp.rawValue] ?? nil }
}

struct Item: Codable, Identifiable {
    let id: String
    var sku: String
    var status: String
    var name: String?
    var brand: String?
    var size: String?
    var kind: String?
    var analysis: Analysis?
    var template: [TemplateField]?
    var measurements: Measurements?
    var ebay: EbayDraft?
    var depop: DepopDraft?
    var pricing: Pricing?
    var purchaseCost: Double?
    var storageLocation: String?
    var notes: String?
    var scheduledAt: String?
    var createdAt: String?
    var listedAt: String?
    var soldAt: String?
    var soldPrice: Double?
    var soldPlatform: String?
    var fees: Double?
    var shippingCost: Double?
    var feesConfirmed: Bool?
    var photos: [Photo]?
    var listings: [ListingRecord]?
    var rendered: Rendered?
    var problems: [String: [String]]?
    var daysListed: Int?
    var profit: Profit?
    var priceSyncErrors: [String]?

    var displayName: String { name?.isEmpty == false ? name! : "Untitled item" }
    var cover: Photo? { photos?.first }
    func listing(_ mp: Marketplace) -> ListingRecord? { listings?.first { $0.marketplace == mp.rawValue } }
    func problems(_ mp: Marketplace) -> [String] { problems?[mp.rawValue] ?? [] }
    func price(_ mp: Marketplace) -> Double? { mp == .ebay ? ebay?.price : depop?.price }
    func renderedText(_ mp: Marketplace) -> RenderedText? { mp == .ebay ? rendered?.ebay : rendered?.depop }
    var listPrice: Double? { soldPrice ?? ebay?.price ?? depop?.price }
}

struct ItemList: Codable { var items: [Item] }

struct UploadResponse: Codable {
    var photos: [Photo]
    var duplicates: [[String]]?
}

struct PublishResult: Codable, Identifiable, Hashable {
    var marketplace: String
    var ok: Bool
    var state: String
    var url: String?
    var error: String?
    var manual: Bool?
    var alreadyListed: Bool?
    var id: String { marketplace }
}

struct PublishResponse: Codable {
    var results: [PublishResult]
    var item: Item
}

struct BulkGroup: Codable, Identifiable, Hashable {
    var photoIds: [String]
    var label: String
    var id: String { photoIds.joined(separator: "-") }
}

struct BulkGrouping: Codable {
    var groups: [BulkGroup]
    var unsure: [String]?
    var duplicates: [[String]]?
}

struct BulkPublishEntry: Codable, Identifiable {
    var itemId: String
    var results: [PublishResult]
    var error: String?
    var id: String { itemId }
}

struct BulkPublishResponse: Codable { var results: [BulkPublishEntry] }

struct IntegrationStatus: Codable, Identifiable, Hashable {
    var marketplace: String
    var name: String
    var configured: Bool
    var connected: Bool
    var mode: String
    var detail: String
    var manualSellUrl: String?
    var id: String { marketplace }
}

/// How the server reaches ChatGPT: "chatgpt_plan" (signed in with ChatGPT), "api_key", or "none".
struct AIStatus: Codable, Hashable {
    var mode: String?
    var signedIn: Bool?
    var needsSignIn: Bool?
    var email: String?
    var model: String?
}

struct IntegrationsResponse: Codable {
    var ai: AIStatus?
    var integrations: [IntegrationStatus]
    var depopTaxonomyLoaded: Bool?
    var ebaySoldData: Bool?
}

struct ConnectResponse: Codable {
    var url: String?
    var connected: Bool?
    var webhook: String?
}

struct MonthStat: Codable, Identifiable, Hashable {
    var month: String
    var sales: Int
    var revenue: Double
    var profit: Double
    var id: String { month }
}

struct PlatformStat: Codable, Identifiable, Hashable {
    var marketplace: String
    var sales: Int
    var revenue: Double
    var id: String { marketplace }
}

struct BrandStat: Codable, Identifiable, Hashable {
    var brand: String
    var sales: Int
    var revenue: Double
    var id: String { brand }
}

struct AttentionEntry: Codable, Identifiable, Hashable {
    var itemId: String
    var marketplace: String
    var state: String
    var error: String?
    var id: String { itemId + marketplace }
}

struct Dashboard: Codable {
    var currency: String?
    var revenue: Double
    var netProfit: Double
    var netProfitConfirmed: Double
    var netProfitEstimated: Double
    var soldCount: Int
    var activeCount: Int
    var averageSalePrice: Double
    var averageDaysToSell: Double?
    var marketplaceFees: Double
    var shippingExpenses: Double
    var costOfGoods: Double
    var inventoryValue: Double
    var inventoryCost: Double?
    var statusCounts: [String: Int]?
    var monthly: [MonthStat]
    var byPlatform: [PlatformStat]
    var topBrands: [BrandStat]
    var needsAttention: [AttentionEntry]?
}

struct EventEntry: Codable, Identifiable, Hashable {
    var id: Int
    var ts: String
    var level: String
    var kind: String
    var message: String
}

struct EventList: Codable { var events: [EventEntry] }

struct NamedOption: Codable, Identifiable, Hashable {
    var id: String
    var name: String
}

struct EbayPolicies: Codable {
    var fulfillment: [NamedOption]
    var payment: [NamedOption]
    var `return`: [NamedOption]
}

struct CategoryList: Codable { var categories: [NamedOption] }

struct DepopSize: Codable, Identifiable, Hashable {
    var id: Int
    var name: String
}

struct DepopOptions: Codable {
    var taxonomyLoaded: Bool
    var productTypes: [NamedOption]
    var sizeSetId: Int?
    var sizes: [DepopSize]
}

struct ParcelSize: Codable, Identifiable, Hashable {
    var id: String
    var title: String
    var subtitle: String?
    var cost: String?
}

struct ShippingProvider: Codable, Identifiable, Hashable {
    var id: String
    var parcelSizes: [ParcelSize]
}

struct DepopAddress: Codable, Identifiable, Hashable {
    var addressId: Int
    var label: String
    var providers: [ShippingProvider]
    var id: Int { addressId }
}

struct DepopShipping: Codable { var addresses: [DepopAddress] }

struct OKResponse: Codable { var ok: Bool? }

extension String {
    var snakeToCamel: String {
        let parts = split(separator: "_")
        guard let first = parts.first else { return self }
        return String(first) + parts.dropFirst().map { $0.prefix(1).uppercased() + $0.dropFirst() }.joined()
    }

    var titleFromSnake: String {
        split(separator: "_").map { $0.prefix(1).uppercased() + $0.dropFirst() }.joined(separator: " ")
    }
}
