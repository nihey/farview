import QuartzCore
import SwiftUI
import UniformTypeIdentifiers

/// Connects to a computer and shows it until it is closed.
struct WatchScreen: View {
    let computer: Computer
    let password: String?
    let accepted: (_ fingerprint: String) -> Void
    let edit: () -> Void
    let close: () -> Void
    var initialMonitor: Int = 1
    @State private var attempt = 0
    @State private var monitor: Int
    @State private var direct = false
    @State private var targetFps: Double?

    init(
        computer: Computer, password: String?, accepted: @escaping (_ fingerprint: String) -> Void,
        edit: @escaping () -> Void, close: @escaping () -> Void, initialMonitor: Int = 1
    ) {
        self.computer = computer
        self.password = password
        self.accepted = accepted
        self.edit = edit
        self.close = close
        self.initialMonitor = initialMonitor
        _monitor = State(initialValue: min(max(1, initialMonitor), computer.monitors))
        _targetFps = State(initialValue: computer.fps)
    }

    var body: some View {
        if let password {
            Attempt(
                computer: computer.showing(monitor: monitor), password: password, accepted: accepted,
                direct: $direct, targetFps: $targetFps,
                nextMonitor: computer.monitors > 1 ? computer.monitor(after: monitor) : nil,
                show: { monitor = $0 }, tryAgain: { attempt += 1 }, edit: edit, close: close
            )
            .id([attempt, monitor])
        } else {
            EndedText(
                text: "The saved password can no longer be read. Edit the computer and type it again.",
                tryAgain: nil, edit: edit, close: close)
        }
    }
}

private struct Attempt: View {
    private let computer: Computer
    private let password: String
    @Binding private var direct: Bool
    @Binding private var targetFps: Double?
    private let nextMonitor: Int?
    private let show: (_ monitor: Int) -> Void
    private let tryAgain: () -> Void
    private let edit: () -> Void
    private let close: () -> Void
    @StateObject private var session: LiveSession

    init(
        computer: Computer, password: String, accepted: @escaping (_ fingerprint: String) -> Void,
        direct: Binding<Bool>, targetFps: Binding<Double?>, nextMonitor: Int?,
        show: @escaping (_ monitor: Int) -> Void, tryAgain: @escaping () -> Void,
        edit: @escaping () -> Void, close: @escaping () -> Void
    ) {
        self.computer = computer
        self.password = password
        _direct = direct
        _targetFps = targetFps
        self.nextMonitor = nextMonitor
        self.show = show
        self.tryAgain = tryAgain
        self.edit = edit
        self.close = close
        _session = StateObject(
            wrappedValue: LiveSession(computer, accepted: accepted) { text in
                // Not to the person's other devices.
                UIPasteboard.general.setItems(
                    [[UTType.utf8PlainText.identifier: text]], options: [.localOnly: true])
            })
    }

    var body: some View {
        content
            .onAppear { session.open(password: password) }
            .onDisappear { session.close() }
    }

    @ViewBuilder private var content: some View {
        switch session.state {
        case .connecting:
            // Also without the status bar, so that it does not flash when the monitor changes.
            Waiting(name: computer.name, close: close).statusBarHidden()
        case .question(let trust, let fingerprint):
            CertificateQuestion(changed: trust == .changed, fingerprint: fingerprint) { trusted in
                session.answer(trusted)
                if !trusted { close() }
            }
        case .live(let picture):
            LiveScreen(
                remote: session.remote, picture: picture, direct: $direct, targetFps: $targetFps,
                nextMonitor: nextMonitor, show: show, close: close)
        case .ended(let end):
            EndedText(
                text: text(for: end), tryAgain: tryAgain,
                edit: end == .loginRefused ? edit : nil, close: close)
        }
    }

    private func text(for end: RemoteSession.End) -> LocalizedStringKey {
        switch end {
        case .closed: "The computer closed the connection."
        case .unreachable:
            "\(computer.name) does not answer. It may be off or asleep, or this device is not on its network. Check that Tailscale is on, and that Settings let farview use the local network."
        case .loginRefused: "The computer refused the user name or password."
        case .lost: "The connection was lost."
        case .certificateRefused, .failed: "The connection failed."
        }
    }
}

private struct Waiting: View {
    let name: String
    let close: () -> Void

    var body: some View {
        VStack(spacing: 24) {
            ProgressView().controlSize(.large)
            Text("Connecting to \(name)…").multilineTextAlignment(.center)
            Button("Cancel", action: close)
        }
        .padding(32)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

private struct EndedText: View {
    let text: LocalizedStringKey
    let tryAgain: (() -> Void)?
    let edit: (() -> Void)?
    let close: () -> Void

    var body: some View {
        VStack(spacing: 20) {
            Text(text).multilineTextAlignment(.center)
            if let tryAgain { MainButton(title: "Try again", action: tryAgain) }
            if let edit { Button("Edit computer", action: edit) }
            Button("Back", action: close)
        }
        .padding(32)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

private struct CertificateQuestion: View {
    let changed: Bool
    let fingerprint: String
    let answer: (Bool) -> Void

    /// Four rows of eight pairs, easy to compare.
    private var rows: String {
        let pairs = fingerprint.split(separator: ":")
        return stride(from: 0, to: pairs.count, by: 8)
            .map { pairs[$0..<min($0 + 8, pairs.count)].joined(separator: " ") }
            .joined(separator: "\n")
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Text(changed ? "This may not be your computer" : "Is this your computer?")
                    .font(.title.bold())
                Text(
                    changed
                        ? "It identifies itself differently than before. That happens after it is set up again, but also when someone pretends to be it. Your password was not sent."
                        : "This is the first connection to it. If you are not on your own network, compare this code with the one the computer shows."
                )
                Text(verbatim: rows).font(.body.monospaced()).textSelection(.enabled)
                HStack(spacing: 16) {
                    if changed {
                        MainButton(title: "Cancel") { answer(false) }
                        Button("Trust it from now on", role: .destructive) { answer(true) }
                    } else {
                        MainButton(title: "Connect") { answer(true) }
                        Button("Cancel") { answer(false) }
                    }
                }
            }
            .padding(24)
            .frame(maxWidth: 560, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
    }
}

/// The computer's screen, and what a phone lacks to work it.
private struct LiveScreen: View {
    let remote: RemoteSession
    let picture: Picture
    @Binding var direct: Bool
    @Binding var targetFps: Double?
    let nextMonitor: Int?
    let show: (_ monitor: Int) -> Void
    let close: () -> Void
    @State private var keyboard: RemoteKeyboard
    @State private var typing = false
    @State private var tuningFps = false
    @State private var liveFps = 0.0
    @State private var fpsMeter = FpsMeter()
    @State private var closing = false
    @State private var missing = 0

    init(
        remote: RemoteSession, picture: Picture, direct: Binding<Bool>,
        targetFps: Binding<Double?>, nextMonitor: Int?,
        show: @escaping (_ monitor: Int) -> Void, close: @escaping () -> Void
    ) {
        self.remote = remote
        self.picture = picture
        _direct = direct
        _targetFps = targetFps
        self.nextMonitor = nextMonitor
        self.show = show
        self.close = close
        _keyboard = State(initialValue: RemoteKeyboard(remote))
    }

    var body: some View {
        VStack(spacing: 0) {
            Screen(
                remote: remote, picture: picture, direct: direct, targetFps: targetFps,
                onFrame: { liveFps = fpsMeter.tick(now: CACurrentMediaTime()) }
            )
            .background { Typing(active: $typing, typed: type, tapped: { keyboard.tap($0) }) }
            .overlay(alignment: .bottom) { if missing > 0 { notice } }
            if typing { KeyRow(keyboard: $keyboard) }
            if tuningFps {
                FpsRow(liveFps: liveFps, targetFps: $targetFps)
            }
            buttons
        }
        .background(Color.page.ignoresSafeArea())
        .statusBarHidden()
        .persistentSystemOverlays(.hidden)
        .defersSystemGestures(on: .all)
        .onAppear { UIApplication.shared.isIdleTimerDisabled = true }
        .onDisappear { UIApplication.shared.isIdleTimerDisabled = false }
        .task {
            while !Task.isCancelled {
                liveFps = fpsMeter.fps(now: CACurrentMediaTime())
                try? await Task.sleep(for: .milliseconds(500))
            }
        }
        .alert("Close the connection?", isPresented: $closing) {
            Button("Close", action: close)
            Button("Stay", role: .cancel) {}
        } message: {
            Text("The computer stays on, with everything open.")
        }
    }

    private var fpsLabel: String {
        if let targetFps {
            return "\(formatFps(liveFps)) / \(formatTargetFps(targetFps))"
        }
        return formatFps(liveFps)
    }

    private var buttons: some View {
        HStack {
            Button("Keyboard") { typing.toggle() }.frame(maxWidth: .infinity)
            // These two are named after what a tap changes to.
            Button(direct ? "Trackpad" : "Touch") { direct.toggle() }.frame(maxWidth: .infinity)
            if let nextMonitor {
                Button("Monitor \(nextMonitor)") { show(nextMonitor) }.frame(maxWidth: .infinity)
            }
            Button(fpsLabel) { tuningFps.toggle() }.frame(maxWidth: .infinity)
            // The system's own button, which needs no permission each time.
            PasteButton(payloadType: String.self) { texts in
                guard let text = texts.first else { return }
                DispatchQueue.main.async {
                    remote.copy(text)
                    keyboard.paste()
                }
            }
            .labelStyle(.titleOnly)
            .buttonBorderShape(.capsule)
            .frame(maxWidth: .infinity)
            Button("Close") { closing = true }.frame(maxWidth: .infinity)
        }
        .lineLimit(1)
        .minimumScaleFactor(0.7)
        .padding(.vertical, 8)
    }

    private func type(_ text: String) {
        missing = keyboard.type(text)
    }

    private var notice: some View {
        Text("The computer’s keyboard lacks what you typed. Use Paste instead.")
            .font(.subheadline)
            .padding(12)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
            .padding()
            .allowsHitTesting(false)
            .task {
                try? await Task.sleep(for: .seconds(4))
                missing = 0
            }
    }
}

private struct FpsRow: View {
    let liveFps: Double
    @Binding var targetFps: Double?

    var body: some View {
        HStack {
            Text(formatFps(liveFps))
                .font(.subheadline)
                .foregroundStyle(.secondary)
            Spacer()
            HStack(spacing: 8) {
                Button("−") { targetFps = stepWatchFps(targetFps, delta: -1) }
                    .padding(.horizontal, 8)
                Text("Target: \(formatTargetFps(targetFps)) fps")
                    .font(.subheadline)
                Button("+") { targetFps = stepWatchFps(targetFps, delta: 1) }
                    .padding(.horizontal, 8)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
    }
}

/// The keys a phone's keyboard lacks.
private struct KeyRow: View {
    @Binding var keyboard: RemoteKeyboard

    private static let first: [(Key, String)] = [(.escape, "Esc"), (.tab, "Tab")]
    private static let modifiers: [(Key, String)] = [
        (.control, "Ctrl"), (.alt, "Alt"), (.shift, "Shift"), (.command, "Super"),
    ]
    private static let more: [(Key, String)] =
        [
            (.left, "←"), (.up, "↑"), (.down, "↓"), (.right, "→"), (.home, "Home"), (.end, "End"),
            (.pageUp, "PgUp"), (.pageDown, "PgDn"), (.delete, "Del"),
        ] + Key.functionKeys.enumerated().map { ($1, "F\($0 + 1)") }

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 4) {
                ForEach(Self.first, id: \.0) { key, label in plain(key, label) }
                ForEach(Self.modifiers, id: \.0) { key, label in modifier(key, label) }
                ForEach(Self.more, id: \.0) { key, label in plain(key, label) }
            }
            .padding(.horizontal, 8)
        }
        .padding(.top, 6)
    }

    private func plain(_ key: Key, _ label: String) -> some View {
        Button {
            keyboard.tap(key)
        } label: {
            cap(label, armed: false)
        }
    }

    private func modifier(_ key: Key, _ label: String) -> some View {
        let armed = keyboard.armed.contains(key)
        return Button {
            keyboard.toggle(key)
        } label: {
            cap(label, armed: armed)
        }
        .accessibilityAddTraits(armed ? .isSelected : [])
    }

    private func cap(_ label: String, armed: Bool) -> some View {
        Text(verbatim: label)
            .foregroundStyle(armed ? Color.onAccent : Color.accent)
            .padding(.horizontal, 10)
            .frame(minWidth: 40, minHeight: 36)
            .background(armed ? Color.accent : Color.card, in: RoundedRectangle(cornerRadius: 8))
    }
}
