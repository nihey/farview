/// Keys that type nothing, by PC scan code.
enum Key: Int, CaseIterable {
    case escape = 0x01
    case backspace = 0x0E
    case tab = 0x0F
    case enter = 0x1C
    case control = 0x1D
    case shift = 0x2A
    case alt = 0x38
    case command = 0x15B
    case home = 0x147
    case up = 0x148
    case pageUp = 0x149
    case left = 0x14B
    case right = 0x14D
    case end = 0x14F
    case down = 0x150
    case pageDown = 0x151
    case delete = 0x153
    case f1 = 0x3B
    case f2, f3, f4, f5, f6, f7, f8, f9, f10
    case f11 = 0x57
    case f12

    static let functionKeys: [Key] = [.f1, .f2, .f3, .f4, .f5, .f6, .f7, .f8, .f9, .f10, .f11, .f12]
}

/// Where the keys go: a session.
protocol Keys: AnyObject {
    func key(_ scancode: Int, down: Bool)
    /// Returns how many characters the computer's keyboard does not have.
    func type(_ text: String) -> Int
}

extension Keys {
    fileprivate func press(_ key: Key) {
        self.key(key.rawValue, down: true)
        self.key(key.rawValue, down: false)
    }
}

/// The computer's keyboard. Modifiers wait for the next key, as a phone cannot hold two at once.
struct RemoteKeyboard {
    private let keys: Keys
    /// In the order they were armed.
    private(set) var armed: [Key] = []

    init(_ keys: Keys) {
        self.keys = keys
    }

    /// Arms a modifier. A second time presses it alone, as to open the GNOME overview.
    mutating func toggle(_ modifier: Key) {
        if let index = armed.firstIndex(of: modifier) {
            armed.remove(at: index)
            keys.press(modifier)
        } else {
            armed.append(modifier)
        }
    }

    mutating func tap(_ key: Key) {
        withModifiers { $0.press(key) }
    }

    mutating func type(_ text: String) -> Int {
        withModifiers { $0.type(text) }
    }

    /// Terminals want Shift too: arm it, and this keeps it.
    mutating func paste() {
        armed = [.control] + armed.filter { $0 == .shift }
        _ = type("v")
    }

    private mutating func withModifiers<T>(_ action: (Keys) -> T) -> T {
        let held = armed
        armed = []
        for key in held { keys.key(key.rawValue, down: true) }
        defer { for key in held.reversed() { keys.key(key.rawValue, down: false) } }
        return action(keys)
    }
}
