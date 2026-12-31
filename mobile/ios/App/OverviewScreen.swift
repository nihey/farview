import QuartzCore
import SwiftUI

private struct OverviewTarget: Identifiable {
    let computer: Computer
    let monitor: Int
    var id: String { "\(computer.id.uuidString):\(monitor)" }
    var label: String {
        computer.monitors > 1 ? "\(computer.name) (m\(monitor))" : computer.name
    }
}

/// Live multi-screen grid overseeing every saved computer, monitor, VNC Mac and USB phone.
struct OverviewScreen: View {
    let computers: [Computer]
    let hubClient: HubClient?
    let extraHubTargets: [HubTarget]
    let statsByName: [String: HubStats]
    let passwordOf: (Computer) -> String?
    let open: (Computer, Int) -> Void
    let openHub: (HubTarget) -> Void
    let back: () -> Void

    private var targets: [OverviewTarget] {
        computers.flatMap { computer in
            (1...computer.monitors).map { OverviewTarget(computer: computer, monitor: $0) }
        }
    }

    private let columns = [GridItem(.adaptive(minimum: 165), spacing: 10)]

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVGrid(columns: columns, spacing: 10) {
                    ForEach(targets) { target in
                        OverviewTile(
                            target: target,
                            password: passwordOf(target.computer),
                            stats: statsByName[target.computer.name.lowercased()],
                            open: { open(target.computer, target.monitor) }
                        )
                    }
                    if let hubClient {
                        ForEach(extraHubTargets) { target in
                            HubOverviewTile(
                                client: hubClient,
                                target: target,
                                open: { openHub(target) }
                            )
                        }
                    }
                }
                .padding(12)
            }
            .background(Color.page.ignoresSafeArea())
            .navigationTitle("Overview")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Back", action: back)
                }
            }
        }
    }
}

private struct OverviewTile: View {
    let target: OverviewTarget
    let password: String?
    let stats: HubStats?
    let open: () -> Void
    @StateObject private var session: LiveSession
    @State private var targetFps: Double
    @State private var liveFps = 0.0
    @State private var image: CGImage?
    @State private var fpsMeter = FpsMeter(window: 4.0)
    @State private var pacer = FramePacer()

    private var hasTrustedCert: Bool { target.computer.certificate != nil }

    init(
        target: OverviewTarget, password: String?, stats: HubStats?, open: @escaping () -> Void
    ) {
        self.target = target
        self.password = password
        self.stats = stats
        self.open = open
        _targetFps = State(initialValue: target.computer.fps ?? defaultOverviewFps)
        _session = StateObject(
            wrappedValue: LiveSession(
                target.computer.showing(monitor: target.monitor),
                accepted: { _ in },
                copied: { _ in },
                requireKnownCertificate: true
            )
        )
    }

    private var isLive: Bool {
        if case .live = session.state { return true }
        return false
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 6) {
                Circle()
                    .fill(isLive ? Color.green : Color.orange)
                    .frame(width: 8, height: 8)
                Text(target.label)
                    .font(.caption.bold())
                    .lineLimit(1)
                Spacer(minLength: 2)
                Button("−") { targetFps = stepOverviewFps(targetFps, delta: -1) }
                    .font(.caption.bold())
                    .buttonStyle(.borderless)
                Text("\(formatFps(liveFps))/\(formatTargetFps(targetFps))")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                Button("+") { targetFps = stepOverviewFps(targetFps, delta: 1) }
                    .font(.caption.bold())
                    .buttonStyle(.borderless)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 6)
            .background(Color.card)

            ZStack {
                Color.black
                if let image {
                    Image(decorative: image, scale: 1)
                        .resizable()
                        .scaledToFit()
                } else {
                    Text(statusText)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                        .padding(10)
                }
            }
            .aspectRatio(16.0 / 10.0, contentMode: .fit)
            .contentShape(Rectangle())
            .onTapGesture(perform: open)

            if let text = stats?.text, !text.isEmpty {
                Text(text)
                    .font(.caption2)
                    .foregroundStyle(hubStatsColor(stats?.severity))
                    .lineLimit(1)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .background(Color.card)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .overlay(
            RoundedRectangle(cornerRadius: 12)
                .stroke(Color.secondary.opacity(0.25), lineWidth: 1)
        )
        .onAppear {
            if hasTrustedCert, let password {
                session.open(password: password)
            }
        }
        .onDisappear { session.close() }
        .task {
            var suppressed = false
            while !Task.isCancelled {
                let now = CACurrentMediaTime()
                if case .live(let picture) = session.state {
                    if targetFps < 5.0 {
                        var next: CGImage?
                        if suppressed {
                            session.remote.suppress(false)
                            var waited = 0
                            while next == nil && waited < 600 && !Task.isCancelled {
                                next = picture.ifChanged()
                                if next == nil {
                                    try? await Task.sleep(for: .milliseconds(30))
                                    waited += 30
                                }
                            }
                        } else {
                            next = picture.ifChanged()
                        }
                        session.remote.suppress(true)
                        suppressed = true
                        let done = CACurrentMediaTime()
                        if let next {
                            image = next
                            liveFps = fpsMeter.tick(now: done)
                        } else {
                            liveFps = fpsMeter.fps(now: done)
                        }
                        let elapsedMs = Int((done - now) * 1000.0)
                        let gapMs = max(150, Int(1000.0 / max(0.1, targetFps)) - elapsedMs)
                        try? await Task.sleep(for: .milliseconds(gapMs))
                    } else {
                        if suppressed {
                            session.remote.suppress(false)
                            suppressed = false
                        }
                        if pacer.shouldDraw(now: now, targetFps: targetFps),
                            let next = picture.ifChanged()
                        {
                            image = next
                            liveFps = fpsMeter.tick(now: now)
                        } else {
                            liveFps = fpsMeter.fps(now: now)
                        }
                        let sleepMs = max(16, Int(1000.0 / max(1.0, targetFps * 2.0)))
                        try? await Task.sleep(for: .milliseconds(sleepMs))
                    }
                } else {
                    suppressed = false
                    liveFps = fpsMeter.fps(now: now)
                    try? await Task.sleep(for: .milliseconds(400))
                }
            }
        }
    }

    private var statusText: String {
        if password == nil { return "Edit computer to re-enter password" }
        if !hasTrustedCert { return "Tap to verify certificate" }
        switch session.state {
        case .connecting, .question: return "Looking for it…"
        case .live: return ""
        case .ended(let end):
            switch end {
            case .certificateRefused: return "Tap to verify certificate"
            case .unreachable: return "Not reachable from this network"
            case .loginRefused: return "Login refused"
            default: return "Connection lost"
            }
        }
    }
}

private struct HubOverviewTile: View {
    let client: HubClient
    let target: HubTarget
    let open: () -> Void
    @State private var targetFps: Double
    @State private var liveFps = 0.0
    @State private var image: UIImage?
    @State private var errorText: String?
    @State private var fpsMeter = FpsMeter(window: 4.0)

    init(client: HubClient, target: HubTarget, open: @escaping () -> Void) {
        self.client = client
        self.target = target
        self.open = open
        _targetFps = State(initialValue: target.fps ?? defaultOverviewFps)
    }

    private var isLive: Bool { image != nil && errorText == nil }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 6) {
                Circle()
                    .fill(isLive ? Color.green : Color.orange)
                    .frame(width: 8, height: 8)
                Text(target.name)
                    .font(.caption.bold())
                    .lineLimit(1)
                Spacer(minLength: 2)
                Button("−") { targetFps = stepOverviewFps(targetFps, delta: -1) }
                    .font(.caption.bold())
                    .buttonStyle(.borderless)
                Text("\(formatFps(liveFps))/\(formatTargetFps(targetFps))")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                Button("+") { targetFps = stepOverviewFps(targetFps, delta: 1) }
                    .font(.caption.bold())
                    .buttonStyle(.borderless)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 6)
            .background(Color.card)

            ZStack {
                Color.black
                if let image, errorText == nil {
                    Image(uiImage: image)
                        .resizable()
                        .scaledToFit()
                } else {
                    Text(errorText ?? "Looking for it…")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                        .padding(10)
                }
            }
            .aspectRatio(16.0 / 10.0, contentMode: .fit)
            .contentShape(Rectangle())
            .onTapGesture(perform: open)

            if let text = target.stats?.text, !text.isEmpty {
                Text(text)
                    .font(.caption2)
                    .foregroundStyle(hubStatsColor(target.stats?.severity))
                    .lineLimit(1)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .background(Color.card)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .overlay(
            RoundedRectangle(cornerRadius: 12)
                .stroke(Color.secondary.opacity(0.25), lineWidth: 1)
        )
        .task(id: target.id) {
            while !Task.isCancelled {
                let started = CACurrentMediaTime()
                let result = await client.fetchScreen(id: target.id, monitor: 1, maxW: 540, maxH: 540)
                let ok: Bool
                switch result {
                case .success(let frame):
                    image = frame.image
                    errorText = nil
                    liveFps = fpsMeter.tick(now: CACurrentMediaTime())
                    ok = true
                case .failure(let error):
                    errorText = error.localizedDescription
                    liveFps = fpsMeter.fps(now: CACurrentMediaTime())
                    ok = false
                }
                let elapsed = CACurrentMediaTime() - started
                let gap = (1.0 / max(0.1, targetFps)) - elapsed
                let sleepMs = ok ? max(150, Int(gap * 1000)) : 3000
                try? await Task.sleep(for: .milliseconds(sleepMs))
            }
        }
    }
}
