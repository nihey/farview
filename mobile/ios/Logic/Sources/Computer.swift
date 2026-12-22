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
    /// The certificate the person accepted, if any yet.
    var certificate: String?
}

extension Computer {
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
            certificate: pairing.certificate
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
