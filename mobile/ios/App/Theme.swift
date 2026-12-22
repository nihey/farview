import SwiftUI

extension Color {
    static let page = Color(day: 0xEDF3F5, night: 0x0F1F26)
    static let card = Color(day: 0xFFFFFF, night: 0x182D35)
    static let accent = Color(day: 0x1E4B5C, night: 0xA5CFDD)
    static let onAccent = Color(day: 0xFFFFFF, night: 0x0C2C38)
    static let line = Color(day: 0x7C949D, night: 0x6E8790)
    /// The light of a screen seen from afar. Only used for computers that answer.
    static let lamp = Color(day: 0xF6D77A, night: 0xF6D77A)

    private init(day: Int, night: Int) {
        self.init(uiColor: UIColor { $0.userInterfaceStyle == .dark ? UIColor(night) : UIColor(day) })
    }
}

extension UIColor {
    fileprivate convenience init(_ rgb: Int) {
        self.init(
            red: CGFloat(rgb >> 16 & 0xFF) / 255, green: CGFloat(rgb >> 8 & 0xFF) / 255,
            blue: CGFloat(rgb & 0xFF) / 255, alpha: 1
        )
    }
}

/// The one thing to do on a screen.
struct MainButton: View {
    let title: LocalizedStringKey
    var wide = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            // The system's white is hard to read on the light accent of the dark theme.
            Text(title).foregroundStyle(Color.onAccent).frame(maxWidth: wide ? .infinity : nil)
        }
        .buttonStyle(.borderedProminent)
    }
}

/// A small screen, lit when the computer answers. The text beside it says the same.
struct Monitor: View {
    let lit: Bool

    var body: some View {
        Canvas { canvas, size in
            let edge = size.height * 0.055
            let screen = CGRect(
                x: edge / 2, y: edge / 2, width: size.width - edge, height: size.height * 0.76
            )
            let shape = Path(roundedRect: screen, cornerRadius: size.height * 0.1)
            if lit { canvas.fill(shape, with: .color(.lamp)) }
            canvas.stroke(shape, with: .color(.line), lineWidth: edge)

            let foot = size.height * 0.94
            var neck = Path()
            neck.move(to: CGPoint(x: size.width / 2, y: screen.maxY))
            neck.addLine(to: CGPoint(x: size.width / 2, y: foot))
            canvas.stroke(neck, with: .color(.line), lineWidth: edge * 2)
            var base = Path()
            base.move(to: CGPoint(x: size.width * 0.3, y: foot))
            base.addLine(to: CGPoint(x: size.width * 0.7, y: foot))
            canvas.stroke(base, with: .color(.line), lineWidth: edge)
        }
        .accessibilityHidden(true)
    }
}
