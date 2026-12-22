import Foundation
import Network
import Security

/// The person's computers. A file of the app lists them, and the Keychain holds their passwords.
@MainActor
final class Computers: ObservableObject {
    @Published private(set) var all: [Computer] = []
    /// Something could not be saved.
    @Published var failed = false
    private let file = URL.applicationSupportDirectory.appending(path: "computers.json")

    init() {
        guard let data = try? Data(contentsOf: file) else {
            // The Keychain survives deleting the app, so a new one starts clean.
            Passwords.removeAll()
            return
        }
        all = (try? JSONDecoder().decode([Computer].self, from: data)) ?? []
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
        remove(for: computer)
        var item = query(for: computer)
        item[kSecValueData] = Data(password.utf8)
        item[kSecAttrAccessible] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(item as CFDictionary, nil) == errSecSuccess
    }

    static func read(for computer: Computer) -> String? {
        var item = query(for: computer)
        item[kSecReturnData] = true
        var found: CFTypeRef?
        guard SecItemCopyMatching(item as CFDictionary, &found) == errSecSuccess else { return nil }
        return (found as? Data).flatMap { String(data: $0, encoding: .utf8) }
    }

    static func remove(for computer: Computer) {
        SecItemDelete(query(for: computer) as CFDictionary)
    }

    static func removeAll() {
        let all: [CFString: Any] = [kSecClass: kSecClassGenericPassword, kSecAttrService: service]
        SecItemDelete(all as CFDictionary)
    }

    private static func query(for computer: Computer) -> [CFString: Any] {
        [
            kSecClass: kSecClassGenericPassword, kSecAttrService: service,
            kSecAttrAccount: computer.id.uuidString,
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
