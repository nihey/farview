import Foundation

let rdpPort = 3389
let hubPort = 3399

/// An authenticated farview hub exposing VNC, USB phones and live stats over TLS.
struct HubPairing: Equatable, Decodable {
    var name: String
    var hosts: [String]
    var port = hubPort
    var token: String
    var certificate: String

    private enum CodingKeys: String, CodingKey {
        case name, hosts, port, token, certificate
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        name = try values.decode(String.self, forKey: .name)
        hosts = try values.decode([String].self, forKey: .hosts)
        port = try values.decodeIfPresent(Int.self, forKey: .port) ?? hubPort
        token = try values.decode(String.self, forKey: .token)
        certificate = try values.decode(String.self, forKey: .certificate)

        let usable =
            !hosts.isEmpty && (1...65535).contains(port)
            && !token.trimmingCharacters(in: .whitespaces).isEmpty
            && hosts.allSatisfy { !$0.trimmingCharacters(in: .whitespaces).isEmpty }
            && isFingerprint(certificate)
        if !usable {
            throw DecodingError.dataCorrupted(
                .init(codingPath: [], debugDescription: "not a usable farview hub")
            )
        }
    }
}

/// Everything extracted from scanning one QR code.
struct PairingPayload: Equatable {
    var computers: [Pairing]
    var hub: HubPairing?
}

/// A computer as "farview --pair" describes it in a QR code.
struct Pairing: Equatable, Decodable {
    private static let version = 1

    var name: String
    /// The same computer on different networks, such as at home and over Tailscale.
    var hosts: [String]
    var username: String
    var password: String
    var port = rdpPort
    var keyboard: String?
    /// Each has its own port, counting up from the main monitor's.
    var monitors = 1
    /// The SHA-256 fingerprint of its certificate, so the first connection is safe too.
    var certificate: String?
    /// Optional target frames per second (0 < fps <= 60).
    var fps: Double?

    fileprivate enum CodingKeys: String, CodingKey {
        case farview, name, hosts, username, password, port, keyboard, monitors, certificate, fps
    }

    /// Nil when the text is not a single-computer farview code.
    init?(code: String) {
        guard let pairing = try? JSONDecoder().decode(Pairing.self, from: Data(code.utf8)) else {
            return nil
        }
        self = pairing
    }

    /// Reads a single-computer code or an all-computers + optional hub bundle from "farview --pair".
    static func readPayload(code: String) -> PairingPayload? {
        let data = Data(code.utf8)
        if let bundle = try? JSONDecoder().decode(PairingBundle.self, from: data) {
            return PairingPayload(computers: bundle.computers, hub: bundle.hub)
        }
        return Pairing(code: code).map { PairingPayload(computers: [$0], hub: nil) }
    }

    /// Reads either a single-computer code or an all-computers bundle from "farview --pair".
    static func readAll(code: String) -> [Pairing]? {
        guard let payload = readPayload(code: code), !payload.computers.isEmpty else { return nil }
        return payload.computers
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        let version = try values.decode(Int.self, forKey: .farview)
        try self.init(values: values, version: version)
    }

    fileprivate init(values: KeyedDecodingContainer<CodingKeys>, version: Int) throws {
        name = try values.decode(String.self, forKey: .name)
        hosts = try values.decode([String].self, forKey: .hosts)
        username = try values.decode(String.self, forKey: .username)
        password = try values.decode(String.self, forKey: .password)
        port = try values.decodeIfPresent(Int.self, forKey: .port) ?? rdpPort
        keyboard = try values.decodeIfPresent(String.self, forKey: .keyboard)
        monitors = try values.decodeIfPresent(Int.self, forKey: .monitors) ?? 1
        certificate = try values.decodeIfPresent(String.self, forKey: .certificate)
        fps = try values.decodeIfPresent(Double.self, forKey: .fps)

        let usable =
            version == Self.version && !hosts.isEmpty && (1...65535).contains(port)
            && monitors >= 1 && monitors <= 65536 - port
            && hosts.allSatisfy { !$0.trimmingCharacters(in: .whitespaces).isEmpty }
            && certificate.map(isFingerprint) ?? true
            && fps.map(isValidFps) ?? true
        if !usable {
            throw DecodingError.dataCorrupted(
                .init(codingPath: [], debugDescription: "not a usable farview code")
            )
        }
    }
}

private struct BundleEntry: Decodable {
    let pairing: Pairing

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: Pairing.CodingKeys.self)
        let version = try values.decodeIfPresent(Int.self, forKey: .farview) ?? 1
        pairing = try Pairing(values: values, version: version)
    }
}

private struct PairingBundle: Decodable {
    let computers: [Pairing]
    let hub: HubPairing?

    private enum CodingKeys: String, CodingKey {
        case farview, computers, hub
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        let version = try values.decode(Int.self, forKey: .farview)
        let entries = try values.decodeIfPresent([BundleEntry].self, forKey: .computers) ?? []
        let hub = try values.decodeIfPresent(HubPairing.self, forKey: .hub)
        guard version == 1, !entries.isEmpty || hub != nil else {
            throw DecodingError.dataCorrupted(
                .init(codingPath: [], debugDescription: "not a usable farview bundle")
            )
        }
        computers = entries.map(\.pairing)
        self.hub = hub
    }
}

private func isFingerprint(_ text: String) -> Bool {
    text.range(of: "^([0-9a-fA-F]{2}:){31}[0-9a-fA-F]{2}$", options: .regularExpression) != nil
}
