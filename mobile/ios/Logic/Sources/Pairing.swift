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

    private enum CodingKeys: String, CodingKey {
        case farview, name, hosts, username, password, port, keyboard, monitors, certificate, fps
    }

    /// Nil when the text is not a farview code.
    init?(code: String) {
        guard let pairing = try? JSONDecoder().decode(Pairing.self, from: Data(code.utf8)) else {
            return nil
        }
        self = pairing
    }

    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        let version = try values.decode(Int.self, forKey: .farview)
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

private func isFingerprint(_ text: String) -> Bool {
    text.range(of: "^([0-9a-fA-F]{2}:){31}[0-9a-fA-F]{2}$", options: .regularExpression) != nil
}
