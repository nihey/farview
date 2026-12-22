import SwiftUI

/// An invisible view that the keyboard types into. Each change is sent on at once.
struct Typing: UIViewRepresentable {
    @Binding var active: Bool
    let typed: (String) -> Void
    let tapped: (Key) -> Void

    func makeUIView(context: Context) -> TypingView { TypingView() }

    func updateUIView(_ view: TypingView, context: Context) {
        view.typed = typed
        view.tapped = tapped
        view.closed = { active = false }
        if active == view.isFirstResponder { return }
        // Not while SwiftUI is still updating its views.
        DispatchQueue.main.async {
            _ = active ? view.becomeFirstResponder() : view.resignFirstResponder()
        }
    }
}

final class TypingView: UIView, UIKeyInput {
    var typed: (String) -> Void = { _ in }
    var tapped: (Key) -> Void = { _ in }
    var closed: () -> Void = {}

    // Commands and passwords must arrive as typed: no corrections, nothing learned.
    var autocorrectionType = UITextAutocorrectionType.no
    var autocapitalizationType = UITextAutocapitalizationType.none
    var spellCheckingType = UITextSpellCheckingType.no
    var smartQuotesType = UITextSmartQuotesType.no
    var smartDashesType = UITextSmartDashesType.no
    var smartInsertDeleteType = UITextSmartInsertDeleteType.no

    override var canBecomeFirstResponder: Bool { true }

    override func resignFirstResponder() -> Bool {
        let resigned = super.resignFirstResponder()
        if resigned { closed() }
        return resigned
    }

    /// Always, or the keyboard would not report a backspace.
    var hasText: Bool { true }

    func insertText(_ text: String) { typed(text) }

    func deleteBackward() { tapped(.backspace) }

    /// Keys of a real keyboard that type nothing.
    override func pressesBegan(_ presses: Set<UIPress>, with event: UIPressesEvent?) {
        var others: Set<UIPress> = []
        for press in presses {
            if let code = press.key?.keyCode, let key = Self.keys[code] {
                tapped(key)
            } else {
                others.insert(press)
            }
        }
        if !others.isEmpty { super.pressesBegan(others, with: event) }
    }

    private static let keys: [UIKeyboardHIDUsage: Key] = [
        .keyboardEscape: .escape, .keyboardTab: .tab,
        .keyboardUpArrow: .up, .keyboardDownArrow: .down,
        .keyboardLeftArrow: .left, .keyboardRightArrow: .right,
        .keyboardHome: .home, .keyboardEnd: .end,
        .keyboardPageUp: .pageUp, .keyboardPageDown: .pageDown,
        .keyboardDeleteForward: .delete,
        .keyboardF1: .f1, .keyboardF2: .f2, .keyboardF3: .f3, .keyboardF4: .f4,
        .keyboardF5: .f5, .keyboardF6: .f6, .keyboardF7: .f7, .keyboardF8: .f8,
        .keyboardF9: .f9, .keyboardF10: .f10, .keyboardF11: .f11, .keyboardF12: .f12,
    ]
}
