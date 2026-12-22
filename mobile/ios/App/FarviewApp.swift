import LocalAuthentication
import SwiftUI

@main
struct FarviewApp: App {
    @Environment(\.scenePhase) private var phase
    @StateObject private var lock = Lock()
    @StateObject private var computers = Computers()
    /// Sessions end when the app leaves the screen, and start again when it returns.
    @State private var onScreen = false

    var body: some Scene {
        WindowGroup {
            Group {
                if lock.isOpen {
                    HomeScreen(computers: computers, visible: onScreen)
                        .overlay { if phase != .active { Curtain() } }
                } else {
                    LockedScreen(lock: lock)
                }
            }
            .tint(.accent)
            .background(Color.page.ignoresSafeArea())
            .onChange(of: phase) { phase in
                // Prompts of the system make the app inactive, but only leaving it counts.
                if phase == .background {
                    onScreen = false
                    lock.left()
                } else if phase == .active, !onScreen {
                    onScreen = true
                    lock.returned()
                }
            }
        }
    }
}

/// Opens with the face, fingerprint or passcode of the device.
@MainActor
final class Lock: ObservableObject {
    /// Long enough to copy something from another app.
    private static let staysOpen = Duration.seconds(60)

    @Published private(set) var isOpen = false
    /// False when the device has no passcode.
    @Published private(set) var canOpen = true
    private var leftAt: ContinuousClock.Instant?
    private var asking = false

    func left() {
        leftAt = .now
    }

    func returned() {
        if let leftAt, leftAt.duration(to: .now) > Self.staysOpen { isOpen = false }
        if !isOpen { open() }
    }

    func open() {
        let context = LAContext()
        canOpen = context.canEvaluatePolicy(.deviceOwnerAuthentication, error: nil)
        if !canOpen || asking { return }
        asking = true
        Task {
            let reason = String(localized: "Your computers are locked.")
            let passed = try? await context.evaluatePolicy(
                .deviceOwnerAuthentication, localizedReason: reason)
            isOpen = passed ?? false
            asking = false
        }
    }
}

/// Hides the app in the list of recent apps.
private struct Curtain: View {
    var body: some View {
        Color.page.ignoresSafeArea().overlay { Monitor(lit: false).frame(width: 96, height: 72) }
    }
}

private struct LockedScreen: View {
    @ObservedObject var lock: Lock

    var body: some View {
        VStack(spacing: 24) {
            Monitor(lit: false).frame(width: 96, height: 72)
            if lock.canOpen {
                Text("Your computers are locked.")
                MainButton(title: "Unlock", action: lock.open)
            } else {
                Text(
                    "Set a passcode on this device first. It keeps your computers safe if the device is lost."
                )
                MainButton(title: "Try again", action: lock.open)
            }
        }
        .multilineTextAlignment(.center)
        .padding(32)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}
