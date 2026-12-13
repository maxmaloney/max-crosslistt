import Foundation

struct APIError: LocalizedError {
    let message: String
    let status: Int
    var errorDescription: String? { message }

    /// True when the request never reached the server (offline, DNS, timeout).
    var isNetwork: Bool { status == 0 }
}

/// Thin async client for the Max Crosslist server.
final class APIClient {
    static let shared = APIClient()

    private let session: URLSession
    private let decoder: JSONDecoder

    private init() {
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 120      // AI analysis of many photos can take a while
        config.timeoutIntervalForResource = 600
        config.waitsForConnectivity = false
        session = URLSession(configuration: config)
        decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
    }

    private func makeRequest(_ method: String, _ path: String, query: [URLQueryItem]) throws -> URLRequest {
        guard ServerConfig.isSet, var comps = URLComponents(string: ServerConfig.baseURL + path) else {
            throw APIError(message: "Connect to your server in Settings first.", status: 0)
        }
        if !query.isEmpty { comps.queryItems = query }
        guard let url = comps.url else { throw APIError(message: "The server address is not valid.", status: 0) }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.setValue("Bearer \(ServerConfig.token)", forHTTPHeaderField: "Authorization")
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        return req
    }

    private func send(_ req: URLRequest, retries: Int) async throws -> Data {
        var attempt = 0
        while true {
            do {
                let (data, response) = try await session.data(for: req)
                guard let http = response as? HTTPURLResponse else {
                    throw APIError(message: "Unexpected response from the server.", status: 0)
                }
                if (200..<300).contains(http.statusCode) { return data }
                // Automatic retry for rate limits and brief server hiccups on safe requests.
                if attempt < retries, http.statusCode == 429 || http.statusCode == 503 {
                    attempt += 1
                    try await Task.sleep(nanoseconds: UInt64(attempt) * 800_000_000)
                    continue
                }
                var message = "Request failed (\(http.statusCode))."
                if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                    if let detail = obj["detail"] as? String {
                        message = detail
                    } else if let list = obj["detail"] as? [[String: Any]] {
                        message = list.compactMap { $0["msg"] as? String }.joined(separator: " ")
                    }
                }
                if http.statusCode == 401 { message = "The app token was rejected. Check it in Settings." }
                throw APIError(message: message, status: http.statusCode)
            } catch let error as APIError {
                throw error
            } catch is CancellationError {
                throw CancellationError()
            } catch {
                if attempt < retries {
                    attempt += 1
                    try await Task.sleep(nanoseconds: UInt64(attempt) * 800_000_000)
                    continue
                }
                throw APIError(message: "Can't reach the server. Check your connection.", status: 0)
            }
        }
    }

    private func decode<T: Decodable>(_ data: Data) throws -> T {
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError(message: "The server sent something this app version doesn't understand.", status: -1)
        }
    }

    func get<T: Decodable>(_ path: String, query: [URLQueryItem] = []) async throws -> T {
        try decode(try await send(try makeRequest("GET", path, query: query), retries: 2))
    }

    /// POST / PUT / PATCH / DELETE with an optional JSON body built from plain dictionaries and arrays.
    func call<T: Decodable>(_ method: String, _ path: String, json: Any? = nil,
                            query: [URLQueryItem] = []) async throws -> T {
        var req = try makeRequest(method, path, query: query)
        if let json {
            req.httpBody = try JSONSerialization.data(withJSONObject: json)
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        // Writes are not blindly retried: the server makes publishing idempotent, the app does not guess.
        return try decode(try await send(req, retries: 0))
    }

    func raw(_ method: String, _ path: String, body: Data?) async throws -> [String: Any] {
        var req = try makeRequest(method, path, query: [])
        req.httpBody = body
        if body != nil { req.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        let data = try await send(req, retries: method == "GET" ? 2 : 0)
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }

    private func multipart(_ method: String, _ path: String, field: String, files: [Data],
                           query: [URLQueryItem]) throws -> URLRequest {
        var req = try makeRequest(method, path, query: query)
        let boundary = "mc-\(UUID().uuidString)"
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        var body = Data()
        for (index, file) in files.enumerated() {
            body.append(Data("--\(boundary)\r\n".utf8))
            body.append(Data("Content-Disposition: form-data; name=\"\(field)\"; filename=\"photo\(index).jpg\"\r\n".utf8))
            body.append(Data("Content-Type: image/jpeg\r\n\r\n".utf8))
            body.append(file)
            body.append(Data("\r\n".utf8))
        }
        body.append(Data("--\(boundary)--\r\n".utf8))
        req.httpBody = body
        return req
    }

    func uploadPhotos(_ jpegs: [Data], itemId: String? = nil) async throws -> UploadResponse {
        let query = itemId.map { [URLQueryItem(name: "item_id", value: $0)] } ?? []
        let req = try multipart("POST", "/v1/photos", field: "files", files: jpegs, query: query)
        return try decode(try await send(req, retries: 0))
    }

    func replacePhoto(id: String, jpeg: Data) async throws -> Photo {
        let req = try multipart("PUT", "/v1/photos/\(id)", field: "file", files: [jpeg], query: [])
        return try decode(try await send(req, retries: 0))
    }
}

// MARK: - Endpoints

extension APIClient {
    func items(status: String? = nil, search: String? = nil, sort: String = "newest") async throws -> [Item] {
        var query = [URLQueryItem(name: "sort", value: sort)]
        if let status { query.append(URLQueryItem(name: "status", value: status)) }
        if let search, !search.isEmpty { query.append(URLQueryItem(name: "q", value: search)) }
        let list: ItemList = try await get("/v1/items", query: query)
        return list.items
    }

    func item(_ id: String) async throws -> Item { try await get("/v1/items/\(id)") }

    func createItem(photoIds: [String]) async throws -> Item {
        try await call("POST", "/v1/items", json: ["photo_ids": photoIds])
    }

    func analyze(_ id: String, force: Bool = false) async throws -> Item {
        try await call("POST", "/v1/items/\(id)/analyze", json: ["force": force])
    }

    func setMeasurements(_ id: String, skipped: Bool, unit: String, values: [(String, Double)]) async throws -> Item {
        let body: [String: Any] = ["skipped": skipped, "unit": unit,
                                   "values": values.map { ["name": $0.0, "value": $0.1] as [String: Any] }]
        return try await call("PUT", "/v1/items/\(id)/measurements", json: body)
    }

    func generate(_ id: String, force: Bool = false) async throws -> Item {
        try await call("POST", "/v1/items/\(id)/generate", json: ["force": force])
    }

    func refreshPricing(_ id: String) async throws -> Item { try await call("POST", "/v1/items/\(id)/pricing") }

    func patch(_ id: String, _ body: [String: Any]) async throws -> Item {
        try await call("PATCH", "/v1/items/\(id)", json: body)
    }

    func setPhotos(_ id: String, photoIds: [String]) async throws -> Item {
        try await call("PUT", "/v1/items/\(id)/photos", json: ["photo_ids": photoIds])
    }

    func publish(_ id: String, to marketplaces: [Marketplace]) async throws -> PublishResponse {
        try await call("POST", "/v1/items/\(id)/publish", json: ["marketplaces": marketplaces.map(\.rawValue)])
    }

    func unlist(_ id: String, from marketplaces: [Marketplace]) async throws -> PublishResponse {
        try await call("POST", "/v1/items/\(id)/unlist", json: ["marketplaces": marketplaces.map(\.rawValue)])
    }

    func markListedManually(_ id: String, marketplace: Marketplace, url: String?) async throws -> Item {
        var body: [String: Any] = ["marketplace": marketplace.rawValue]
        if let url, !url.isEmpty { body["url"] = url }
        return try await call("POST", "/v1/items/\(id)/manual-listed", json: body)
    }

    func markSold(_ id: String, marketplace: Marketplace, price: Double, fees: Double?, shipping: Double?) async throws -> Item {
        var body: [String: Any] = ["marketplace": marketplace.rawValue, "price": price]
        if let fees { body["fees"] = fees }
        if let shipping { body["shipping"] = shipping }
        return try await call("POST", "/v1/items/\(id)/mark-sold", json: body)
    }

    func duplicate(_ id: String) async throws -> Item { try await call("POST", "/v1/items/\(id)/duplicate") }

    func delete(_ id: String) async throws {
        let _: OKResponse = try await call("DELETE", "/v1/items/\(id)")
    }

    func deletePhoto(_ id: String) async throws {
        let _: OKResponse = try await call("DELETE", "/v1/photos/\(id)")
    }

    func ebayCategories(_ id: String, query: String) async throws -> [NamedOption] {
        let list: CategoryList = try await get("/v1/items/\(id)/ebay-categories",
                                               query: query.isEmpty ? [] : [URLQueryItem(name: "q", value: query)])
        return list.categories
    }

    func depopOptions(_ id: String, department: String?, productType: String?) async throws -> DepopOptions {
        var query: [URLQueryItem] = []
        if let department { query.append(URLQueryItem(name: "department", value: department)) }
        if let productType { query.append(URLQueryItem(name: "product_type", value: productType)) }
        return try await get("/v1/items/\(id)/depop-options", query: query)
    }

    func bulkGroup(photoIds: [String]) async throws -> BulkGrouping {
        try await call("POST", "/v1/bulk/group", json: ["photo_ids": photoIds])
    }

    func bulkCreate(groups: [[String]]) async throws -> [Item] {
        let list: ItemList = try await call("POST", "/v1/bulk/items", json: ["groups": groups])
        return list.items
    }

    func bulkPublish(itemIds: [String], to marketplaces: [Marketplace]) async throws -> [BulkPublishEntry] {
        let out: BulkPublishResponse = try await call("POST", "/v1/bulk/publish",
            json: ["item_ids": itemIds, "marketplaces": marketplaces.map(\.rawValue)])
        return out.results
    }

    func dashboard(from: Date?, to: Date?) async throws -> Dashboard {
        var query: [URLQueryItem] = []
        if let from { query.append(URLQueryItem(name: "from", value: Fmt.iso(from))) }
        if let to { query.append(URLQueryItem(name: "to", value: Fmt.iso(to))) }
        return try await get("/v1/dashboard", query: query)
    }

    func integrations() async throws -> IntegrationsResponse { try await get("/v1/integrations") }

    func connect(_ mp: Marketplace) async throws -> ConnectResponse {
        try await call("POST", "/v1/integrations/\(mp.rawValue)/connect")
    }

    func disconnect(_ mp: Marketplace) async throws {
        let _: OKResponse = try await call("DELETE", "/v1/integrations/\(mp.rawValue)")
    }

    func events() async throws -> [EventEntry] {
        let list: EventList = try await get("/v1/events")
        return list.events
    }

    func registerDevice(token: String) async throws {
        let _: OKResponse = try await call("POST", "/v1/devices", json: ["token": token])
    }

    func ebayPolicies() async throws -> EbayPolicies { try await get("/v1/integrations/ebay/policies") }
    func depopShipping() async throws -> DepopShipping { try await get("/v1/integrations/depop/shipping") }
}
