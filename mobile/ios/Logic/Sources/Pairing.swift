import Foundation

let rdpPort = 3389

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

    /// Reads either a single-computer code or an all-computers bundle from "farview --pair".
    static func readAll(code: String) -> [Pairing]? {
        let data = Data(code.utf8)
        if let bundle = try? JSONDecoder().decode(PairingBundle.self, from: data) {
            return bundle.computers
        }
        return Pairing(code: code).map { [$0] }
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

    private enum CodingKeys: String, CodingKey {
        case farview, computers
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        let version = try values.decode(Int.self, forKey: .farview)
        let entries = try values.decode([BundleEntry].self, forKey: .computers)
        guard version == 1, !entries.isEmpty else {
            throw DecodingError.dataCorrupted(
                .init(codingPath: [], debugDescription: "not a usable farview bundle")
            )
        }
        computers = entries.map(\.pairing)
    }
}

private func isFingerprint(_ text: String) -> Bool {
    text.range(of: "^([0-9a-fA-F]{2}:){31}[0-9a-fA-F]{2}$", options: .regularExpression) != nil
}
