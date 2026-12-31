import QuartzCore
import SwiftUI

/// Live viewer (and touch/key controller for Android) for any screen relayed by the farview hub.
struct HubWatchScreen: View {
    let client: HubClient
    let target: HubTarget
    let close: () -> Void

    @State private var targetFps: Double
    @State private var liveFps = 0.0
    @State private var image: UIImage?
    @State private var origWidth = 0
    @State private var origHeight = 0
    @State private var errorText: String?
    @State private var fpsMeter = FpsMeter(window: 4.0)
    @State private var showTypeAlert = false
    @State private var typeText = ""

    init(client: HubClient, target: HubTarget, close: @escaping () -> Void) {
        self.client = client
        self.target = target
        self.close = close
        _targetFps = State(initialValue: target.fps ?? 2.0)
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Button("Back", action: close)
                Text("\(target.name) · \(target.protocolName.uppercased())")
                    .font(.subheadline.bold())
                    .lineLimit(1)
                Spacer(minLength: 4)
                Button("−") { targetFps = stepOverviewFps(targetFps, delta: -1) }
                    .font(.subheadline.bold())
                Text("\(formatFps(liveFps)) / \(formatTargetFps(targetFps))")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Button("+") { targetFps = stepOverviewFps(targetFps, delta: 1) }
                    .font(.subheadline.bold())
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(Color.card)

            GeometryReader { geo in
                ZStack {
                    Color.black
                    if let image {
                        Image(uiImage: image)
                            .resizable()
                            .scaledToFit()
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                            .contentShape(Rectangle())
                            .gesture(
                                DragGesture(minimumDistance: 0)
                                    .onEnded { value in
                                        guard target.controllable,
                                            let s = mapPoint(value.startLocation, in: geo.size),
                                            let e = mapPoint(value.location, in: geo.size)
                                        else { return }
                                        let dist = hypot(Double(e.0 - s.0), Double(e.1 - s.1))
                                        Task {
                                            if dist < 24 {
                                                await client.sendControl(
                                                    id: target.id,
                                                    payload: ["action": "tap", "x": e.0, "y": e.1])
                                            } else {
                                                await client.sendControl(
                                                    id: target.id,
                                                    payload: [
                                                        "action": "swipe", "x1": s.0, "y1": s.1,
                                                        "x2": e.0, "y2": e.1, "ms": 300,
                                                    ])
                                            }
                                        }
                                    }
                            )
                    } else {
                        Text(errorText ?? "Looking for it…")
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                            .padding(24)
                    }
                }
            }

            if target.controllable {
                HStack {
                    Spacer()
                    Button("Back") { sendKey("back") }
                    Spacer()
                    Button("Home") { sendKey("home") }
                    Spacer()
                    Button("Recents") { sendKey("recents") }
                    Spacer()
                    Button("Keyboard") { showTypeAlert = true }
                    Spacer()
                }
                .padding(.vertical, 8)
                .background(Color.card)
            }

            if let text = target.stats?.text, !text.isEmpty {
                Text(text)
                    .font(.caption2)
                    .foregroundStyle(hubStatsColor(target.stats?.severity))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 6)
                    .background(Color.page)
            }
        }
        .background(Color.black.ignoresSafeArea())
        .alert("Keyboard", isPresented: $showTypeAlert) {
            TextField("Text", text: $typeText)
            Button("Send") {
                let sending = typeText
                typeText = ""
                if !sending.isEmpty {
                    Task {
                        await client.sendControl(
                            id: target.id, payload: ["action": "type", "text": sending])
                    }
                }
            }
            Button("Cancel", role: .cancel) {}
        }
        .task(id: target.id) {
            while !Task.isCancelled {
                let started = CACurrentMediaTime()
                let maxDim = target.protocolName == "vnc" ? 1440 : 1080
                let result = await client.fetchScreen(
                    id: target.id, monitor: 1, maxW: maxDim, maxH: maxDim)
                switch result {
                case .success(let frame):
                    image = frame.image
                    origWidth = frame.width
                    origHeight = frame.height
                    errorText = nil
                    liveFps = fpsMeter.tick(now: CACurrentMediaTime())
                case .failure(let error):
                    errorText = error.localizedDescription
                    liveFps = fpsMeter.fps(now: CACurrentMediaTime())
                }
                let elapsed = CACurrentMediaTime() - started
                let gap = (1.0 / max(0.1, targetFps)) - elapsed
                let sleepMs = result.isSuccess ? max(100, Int(gap * 1000)) : 2500
                try? await Task.sleep(for: .milliseconds(sleepMs))
            }
        }
    }

    private func sendKey(_ name: String) {
        Task { await client.sendControl(id: target.id, payload: ["action": "key", "name": name]) }
    }

    private func mapPoint(_ point: CGPoint, in size: CGSize) -> (Int, Int)? {
        guard origWidth > 0, origHeight > 0, size.width > 0, size.height > 0 else { return nil }
        let scale = min(size.width / CGFloat(origWidth), size.height / CGFloat(origHeight))
        let shownW = CGFloat(origWidth) * scale
        let shownH = CGFloat(origHeight) * scale
        let ox = (size.width - shownW) / 2
        let oy = (size.height - shownH) / 2
        let rx = (point.x - ox) / scale
        let ry = (point.y - oy) / scale
        guard rx >= 0, ry >= 0, rx <= CGFloat(origWidth), ry <= CGFloat(origHeight) else {
            return nil
        }
        return (
            min(origWidth - 1, max(0, Int(rx.rounded()))),
            min(origHeight - 1, max(0, Int(ry.rounded())))
        )
    }
}

private extension Result {
    var isSuccess: Bool {
        if case .success = self { return true }
        return false
    }
}

func hubStatsColor(_ severity: String?) -> Color {
    switch severity {
    case "hot": return Color.red
    case "warm": return Color.orange
    default: return Color.secondary
    }
}
