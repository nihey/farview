import Foundation
import Network
import Security

struct HubConfig: Codable, Equatable {
    var name: String
    var hosts: [String]
    var port: Int = hubPort
    var certificate: String
}

/// The person's computers and optional hub. Files list them, and the Keychain holds secrets.
@MainActor
final class Computers: ObservableObject {
    @Published private(set) var all: [Computer] = []
    @Published private(set) var hub: HubConfig?
    /// Something could not be saved.
    @Published var failed = false
    private let file = URL.applicationSupportDirectory.appending(path: "computers.json")
    private let hubFile = URL.applicationSupportDirectory.appending(path: "hub.json")

    init() {
        let hasComputers = FileManager.default.fileExists(atPath: file.path)
        let hasHub = FileManager.default.fileExists(atPath: hubFile.path)
        if !hasComputers && !hasHub {
            // The Keychain survives deleting the app, so a new one starts clean.
            Passwords.removeAll()
            return
        }
        if let data = try? Data(contentsOf: file) {
            all = (try? JSONDecoder().decode([Computer].self, from: data)) ?? []
        }
        if let data = try? Data(contentsOf: hubFile) {
            hub = try? JSONDecoder().decode(HubConfig.self, from: data)
        }
    }

    /// Adds or replaces. Without a password it keeps the one it has.
    func save(_ computer: Computer, password: String? = nil) {
        if let password, !Passwords.save(password, for: computer) {
            failed = true
            return
        }
        if let index = all.firstIndex(where: { $0.id == computer.id }) {
            all[index] = computer
        } else {
            all.append(computer)
        }
        write()
    }

    func remove(_ computer: Computer) {
        all.removeAll { $0.id == computer.id }
        Passwords.remove(for: computer)
        write()
    }

    /// Nil when the device lost it, as after moving to a new one.
    func password(of computer: Computer) -> String? { Passwords.read(for: computer) }

    func saveHub(_ pairing: HubPairing) {
        if !Passwords.saveRaw(pairing.token, account: Self.hubAccount) {
            failed = true
            return
        }
        let saved = HubConfig(
            name: pairing.name, hosts: pairing.hosts, port: pairing.port,
            certificate: pairing.certificate)
        hub = saved
        do {
            try FileManager.default.createDirectory(
                at: hubFile.deletingLastPathComponent(), withIntermediateDirectories: true)
            let options: Data.WritingOptions = [.atomic, .completeFileProtection]
            try JSONEncoder().encode(saved).write(to: hubFile, options: options)
        } catch {
            failed = true
        }
    }

    func tokenOfHub() -> String? { Passwords.readRaw(account: Self.hubAccount) }

    private static let hubAccount = "farview-hub"

    private func write() {
        do {
            try FileManager.default.createDirectory(
                at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
            let options: Data.WritingOptions = [.atomic, .completeFileProtection]
            try JSONEncoder().encode(all).write(to: file, options: options)
        } catch {
            failed = true
        }
    }
}

/// Passwords in the Keychain. They stay on this device: no iCloud, no backups to another one.
private enum Passwords {
    private static let service = "org.nihey.farview"

    static func save(_ password: String, for computer: Computer) -> Bool {
        saveRaw(password, account: computer.id.uuidString)
    }

    static func read(for computer: Computer) -> String? {
        readRaw(account: computer.id.uuidString)
    }

    static func saveRaw(_ secret: String, account: String) -> Bool {
        removeRaw(account: account)
        var item = query(account: account)
        item[kSecValueData] = Data(secret.utf8)
        item[kSecAttrAccessible] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(item as CFDictionary, nil) == errSecSuccess
    }

    static func readRaw(account: String) -> String? {
        var item = query(account: account)
        item[kSecReturnData] = true
        var found: CFTypeRef?
        guard SecItemCopyMatching(item as CFDictionary, &found) == errSecSuccess else { return nil }
        return (found as? Data).flatMap { String(data: $0, encoding: .utf8) }
    }

    static func remove(for computer: Computer) {
        removeRaw(account: computer.id.uuidString)
    }

    static func removeRaw(account: String) {
        SecItemDelete(query(account: account) as CFDictionary)
    }

    static func removeAll() {
        let all: [CFString: Any] = [kSecClass: kSecClassGenericPassword, kSecAttrService: service]
        SecItemDelete(all as CFDictionary)
    }

    private static func query(account: String) -> [CFString: Any] {
        [
            kSecClass: kSecClassGenericPassword, kSecAttrService: service,
            kSecAttrAccount: account,
        ]
    }
}

/// The first of the computer's addresses that answers, or nil when none does.
func reachableHost(of computer: Computer) async -> String? {
    await withTaskGroup(of: String?.self) { group in
        for host in computer.hosts {
            group.addTask { await answers(host, port: computer.port) ? host : nil }
        }
        for await host in group {
            guard let host else { continue }
            group.cancelAll()
            return host
        }
        return nil
    }
}

/// The first of the hub's addresses that answers, or nil when none does.
func reachableHost(of hub: HubConfig) async -> String? {
    await withTaskGroup(of: String?.self) { group in
        for host in hub.hosts {
            group.addTask { await answers(host, port: hub.port) ? host : nil }
        }
        for await host in group {
            guard let host else { continue }
            group.cancelAll()
            return host
        }
        return nil
    }
}

private let knockTimeout = 4.0

private func answers(_ host: String, port: Int) async -> Bool {
    guard let port = NWEndpoint.Port(rawValue: UInt16(port)) else { return false }
    let connection = NWConnection(host: NWEndpoint.Host(host), port: port, using: .tcp)
    let queue = DispatchQueue(label: "knock")
    return await withTaskCancellationHandler {
        await withCheckedContinuation { continuation in
            // Only touched on the queue.
            var waiting = true
            let finish = { (answered: Bool) in
                if !waiting { return }
                waiting = false
                connection.cancel()
                continuation.resume(returning: answered)
            }
            connection.stateUpdateHandler = { state in
                switch state {
                case .ready: finish(true)
                case .waiting(.posix(.ECONNREFUSED)), .failed, .cancelled: finish(false)
                default: break
                }
            }
            queue.asyncAfter(deadline: .now() + knockTimeout) { finish(false) }
            connection.start(queue: queue)
        }
    } onCancel: {
        connection.cancel()
    }
}
