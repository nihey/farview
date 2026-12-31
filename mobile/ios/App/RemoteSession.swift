import CoreGraphics
import Foundation

/// The computer's picture. The library's threads write it and the main thread shows it.
final class Picture {
    let width: Int
    let height: Int
    private let context: CGContext
    private let lock = NSLock()
    private var changed = false

    init?(width: Int, height: Int) {
        guard
            let context = CGContext(
                data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
        else { return nil }
        self.width = width
        self.height = height
        self.context = context
    }

    /// The picture now, or nil when it is the same as the last time.
    func ifChanged() -> CGImage? {
        lock.withLock {
            if !changed { return nil }
            changed = false
            return context.makeImage()
        }
    }

    fileprivate func read(from session: OpaquePointer, x: Int32, y: Int32, width: Int32, height: Int32) {
        lock.withLock {
            guard let pixels = context.data else { return }
            let start = Int(y) * context.bytesPerRow + Int(x) * 4
            fv_read(session, pixels + start, Int32(context.bytesPerRow), x, y, width, height)
            changed = true
        }
    }
}

/// One session in the C library (core/farview.h). Any thread may call it, also after it ended.
final class RemoteSession: Keys {
    /// In the order of fv_end.
    enum End: Int {
        case closed, unreachable, loginRefused, certificateRefused, lost, failed
    }

    /// Called from threads of the library.
    struct Events {
        /// May take its time. The password is sent only after true.
        var certificate: (_ fingerprint: String) -> Bool
        /// A new picture, which the library then keeps up to date.
        var picture: (Picture) -> Void
        var copied: (String) -> Void
        var ended: (End) -> Void
    }

    // Only for a computer without a screen of its own.
    private static let width: UInt32 = 1280
    private static let height: UInt32 = 800

    private let events: Events
    /// Held while opening too, so that the first callbacks wait for the handle.
    private let lock = NSLock()
    private var handle: OpaquePointer?
    /// Only for the library's threads.
    private var picture: Picture?

    init(_ events: Events) {
        self.events = events
    }

    func open(host: String, port: Int, username: String, password: String, keyboard: String) {
        var callbacks = fv_callbacks(
            certificate: { user, fingerprint in
                guard let session = session(user), let fingerprint else { return false }
                return session.events.certificate(String(cString: fingerprint))
            },
            resized: { user, width, height in session(user)?.resized(width, height) },
            painted: { user, x, y, width, height in
                session(user)?.painted(x: x, y: y, width: width, height: height)
            },
            clipboard: { user, text in
                if let text { session(user)?.events.copied(String(cString: text)) }
            },
            ended: { user, reason in
                session(user)?.events.ended(End(rawValue: Int(reason.rawValue)) ?? .failed)
            }
        )
        // Kept alive for the library until "close".
        let user = Unmanaged.passRetained(self)
        let opened = lock.withLock {
            handle = host.withCString { host in
                username.withCString { username in
                    password.withCString { password in
                        keyboard.withCString { keyboard in
                            var config = fv_config(
                                host: host, port: UInt16(port), username: username,
                                password: password, keyboard: keyboard,
                                width: Self.width, height: Self.height)
                            return fv_open(&config, &callbacks, user.toOpaque())
                        }
                    }
                }
            }
            return handle != nil
        }
        if opened { return }
        user.release()
        events.ended(.failed)
    }

    /// Waits for the library's threads, so not from the main thread or a callback.
    func close() {
        let closing = lock.withLock {
            defer { handle = nil }
            return handle
        }
        guard let closing else { return }
        fv_close(closing)
        Unmanaged.passUnretained(self).release()
    }

    func move(to spot: Spot) {
        withHandle { fv_move($0, Int32(spot.x), Int32(spot.y)) }
    }

    func press(_ button: MouseButton, down: Bool, at spot: Spot) {
        let button = fv_button(rawValue: UInt32(button.rawValue))
        withHandle { fv_press($0, button, down, Int32(spot.x), Int32(spot.y)) }
    }

    /// In steps of 120. Positive is right and up.
    func scroll(horizontal: Int, vertical: Int) {
        withHandle { fv_scroll($0, Int32(horizontal), Int32(vertical)) }
    }

    func key(_ scancode: Int, down: Bool) {
        withHandle { fv_key($0, Int32(scancode), down) }
    }

    func type(_ text: String) -> Int {
        Int(withHandle { fv_type($0, text) } ?? 0)
    }

    /// Puts text on the computer's clipboard.
    func copy(_ text: String) {
        withHandle { fv_copy($0, text) }
    }

    /// Asks the computer to pause or resume sending screen updates.
    func suppress(_ suppress: Bool) {
        withHandle { fv_suppress($0, suppress) }
    }

    @discardableResult
    private func withHandle<T>(_ action: (OpaquePointer) -> T) -> T? {
        lock.withLock { handle.map(action) }
    }

    private func resized(_ width: Int32, _ height: Int32) {
        // Not under the lock: "close" may be waiting for this thread, and then there is no handle.
        guard let handle = lock.withLock({ handle }) else { return }
        guard let picture = Picture(width: Int(width), height: Int(height)) else { return }
        self.picture = picture
        picture.read(from: handle, x: 0, y: 0, width: width, height: height)
        events.picture(picture)
    }

    private func painted(x: Int32, y: Int32, width: Int32, height: Int32) {
        guard let handle = lock.withLock({ handle }) else { return }
        picture?.read(from: handle, x: x, y: y, width: width, height: height)
    }
}

private func session(_ user: UnsafeMutableRawPointer?) -> RemoteSession? {
    user.map { Unmanaged<RemoteSession>.fromOpaque($0).takeUnretainedValue() }
}
