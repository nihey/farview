import Foundation

/// A computer the person added. Its password is kept apart, in the Keychain.
struct Computer: Codable, Equatable, Identifiable {
    var id = UUID()
    var name: String
    /// The same computer on different networks. The first to answer is used.
    var hosts: [String]
    var username: String
    var port = rdpPort
    var keyboard = defaultLayout
    /// Each has its own port, counting up from the main monitor's.
    var monitors = 1
    /// The certificate the person accepted, if any yet.
    var certificate: String?
    /// Optional target frames per second (nil means Auto / uncapped).
    var fps: Double?
}

extension Computer {
    /// Written out because computers saved by earlier versions may lack monitors or fps.
    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            id: try values.decode(UUID.self, forKey: .id),
            name: try values.decode(String.self, forKey: .name),
            hosts: try values.decode([String].self, forKey: .hosts),
            username: try values.decode(String.self, forKey: .username),
            port: try values.decode(Int.self, forKey: .port),
            keyboard: try values.decode(String.self, forKey: .keyboard),
            monitors: try values.decodeIfPresent(Int.self, forKey: .monitors) ?? 1,
            certificate: try values.decodeIfPresent(String.self, forKey: .certificate),
            fps: try values.decodeIfPresent(Double.self, forKey: .fps)
        )
    }

    /// The computer, as if that monitor was its only one. The first is 1.
    func showing(monitor: Int) -> Computer {
        var computer = self
        computer.port += monitor - 1
        return computer
    }

    func monitor(after monitor: Int) -> Int { monitor % monitors + 1 }

    /// Scanning a computer again updates it.
    init(_ pairing: Pairing, known: [Computer], country: String) {
        let same = known.first { computer in
            computer.port == pairing.port && computer.hosts.contains(where: pairing.hosts.contains)
        }
        self.init(
            id: same?.id ?? UUID(),
            name: pairing.name,
            hosts: pairing.hosts,
            username: pairing.username,
            port: pairing.port,
            keyboard: pairing.keyboard.flatMap { hasLayout($0) ? $0 : nil } ?? layoutFor(country: country),
            monitors: pairing.monitors,
            certificate: pairing.certificate,
            fps: pairing.fps ?? same?.fps
        )
    }
}

/// The addresses in what the person typed.
func hosts(in text: String) -> [String] {
    text.split { $0.isWhitespace || $0 == "," || $0 == ";" }.map(String.init)
}

enum Trust {
    case new, known, changed

    /// Compares a computer's certificate with the one accepted before.
    init(accepted: String?, offered: String) {
        guard let accepted else {
            self = .new
            return
        }
        self = accepted.lowercased() == offered.lowercased() ? .known : .changed
    }
}
