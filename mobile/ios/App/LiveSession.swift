import UIKit

/// A session as the screen shows it, from looking for the computer to the reason it ended.
/// Used on the main thread, except for what the library calls.
final class LiveSession: ObservableObject {
    enum State {
        case connecting
        case question(Trust, fingerprint: String)
        case live(Picture)
        case ended(RemoteSession.End)
    }

    @Published private(set) var state = State.connecting
    private(set) lazy var remote = RemoteSession(
        .init(
            certificate: { [weak self] in self?.accepts($0) ?? false },
            picture: { [weak self] picture in self?.become(.live(picture)) },
            copied: { [weak self] text in DispatchQueue.main.async { self?.copied(text) } },
            ended: { [weak self] end in self?.become(.ended(end)) }
        )
    )

    private let computer: Computer
    private let accepted: (_ fingerprint: String) -> Void
    private let copied: (String) -> Void
    private let requireKnownCertificate: Bool
    private var search: Task<Void, Never>?
    private let answered = DispatchSemaphore(value: 0)
    private var trusted = false

    init(
        _ computer: Computer, accepted: @escaping (_ fingerprint: String) -> Void,
        copied: @escaping (String) -> Void, requireKnownCertificate: Bool = false
    ) {
        self.computer = computer
        self.accepted = accepted
        self.copied = copied
        self.requireKnownCertificate = requireKnownCertificate
    }

    func open(password: String) {
        search = Task { @MainActor in
            let host = await reachableHost(of: computer)
            if Task.isCancelled { return }
            guard let host else {
                state = .ended(.unreachable)
                return
            }
            remote.open(
                host: host, port: computer.port, username: computer.username, password: password,
                keyboard: computer.keyboard)
        }
    }

    /// Answers the question about the certificate.
    func answer(_ trusted: Bool) {
        guard case .question(_, let fingerprint) = state else { return }
        self.trusted = trusted
        if trusted {
            state = .connecting
            accepted(fingerprint)
        }
        answered.signal()
    }

    func close() {
        search?.cancel()
        answered.signal()
        // Closing waits for the library, which may be waiting for the network. The system stops an
        // app that left the screen soon, so it is asked for the time.
        let task = UIApplication.shared.beginBackgroundTask()
        DispatchQueue.global().async { [remote] in
            remote.close()
            DispatchQueue.main.async { UIApplication.shared.endBackgroundTask(task) }
        }
    }

    private func accepts(_ fingerprint: String) -> Bool {
        let trust = Trust(accepted: computer.certificate, offered: fingerprint)
        if trust == .known { return true }
        if requireKnownCertificate { return false }
        become(.question(trust, fingerprint: fingerprint))
        answered.wait()
        return trusted
    }

    private func become(_ state: State) {
        DispatchQueue.main.async { self.state = state }
    }
}
