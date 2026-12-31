import Foundation

let maxFps = 60.0
let defaultOverviewFps = 2.0
let fpsSteps: [Double] = [0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0, 60.0]

func isValidFps(_ value: Double) -> Bool {
    value.isFinite && value > 0 && value <= maxFps
}

/// Parses user input for target FPS: empty means Auto (nil), invalid returns nil.
func parseFpsInput(_ text: String) -> (valid: Bool, value: Double?) {
    let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    if trimmed.isEmpty { return (true, nil) }
    guard let parsed = Double(trimmed), isValidFps(parsed) else { return (false, nil) }
    return (true, parsed)
}

/// Moves a single-screen target FPS up/down through fpsSteps; nil means Auto (uncapped).
func stepWatchFps(_ current: Double?, delta: Int) -> Double? {
    guard let current else {
        return delta < 0 ? 30.0 : nil
    }
    if delta > 0 {
        for step in fpsSteps where step > current + 1e-6 { return step }
        return nil
    }
    for step in fpsSteps.reversed() where step < current - 1e-6 { return step }
    return fpsSteps.first
}

/// Moves an overview tile's target FPS up/down through fpsSteps.
func stepOverviewFps(_ current: Double, delta: Int) -> Double {
    if delta > 0 {
        for step in fpsSteps where step > current + 1e-6 { return step }
        return fpsSteps.last ?? maxFps
    }
    for step in fpsSteps.reversed() where step < current - 1e-6 { return step }
    return fpsSteps.first ?? 0.5
}

func formatFps(_ value: Double) -> String {
    if value <= 0.05 { return "0 fps" }
    if value < 10.0 { return String(format: "%.1f fps", value) }
    return "\(Int(value.rounded())) fps"
}

func formatTargetFps(_ value: Double?) -> String {
    guard let value else { return "Auto" }
    let whole = Int(value)
    if value == Double(whole) { return "\(whole)" }
    return String(format: "%.1f", value)
}

/// Rolling frames-per-second counter over a sliding time window (seconds).
final class FpsMeter {
    private let window: Double
    private var stamps: [Double] = []

    init(window: Double = 3.0) {
        self.window = window
    }

    @discardableResult
    func tick(now: Double) -> Double {
        stamps.append(now)
        prune(now: now)
        return fps(now: now)
    }

    func fps(now: Double) -> Double {
        prune(now: now)
        guard stamps.count >= 2 else { return 0.0 }
        let span = max(0.001, now - stamps[0])
        return Double(stamps.count - 1) / span
    }

    private func prune(now: Double) {
        let cutoff = now - window
        while stamps.count > 1, stamps[0] < cutoff {
            stamps.removeFirst()
        }
    }
}

/// Decides when a new frame may be drawn to respect an optional target FPS cap.
final class FramePacer {
    private var lastDraw: Double?

    func shouldDraw(now: Double, targetFps: Double?) -> Bool {
        guard let targetFps else {
            lastDraw = now
            return true
        }
        let minGap = (1.0 / max(0.1, targetFps)) * 0.9
        if let last = lastDraw, now - last < minGap {
            return false
        }
        lastDraw = now
        return true
    }
}
