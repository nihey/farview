import Foundation

enum MouseButton: Int {
    // As in fv_button.
    case left = 1
    case middle = 2
    case right = 3
}

/// What fingers can do to the computer and its picture.
protocol Hand: AnyObject {
    func moveBy(_ dx: Double, _ dy: Double)
    func pointAt(_ x: Double, _ y: Double)
    func press(_ button: MouseButton, down: Bool)
    func scrollBy(_ dx: Double, _ dy: Double)
    func zoomBy(_ factor: Double, aroundX x: Double, y: Double)
    func panBy(_ dx: Double, _ dy: Double)
    /// The finger was still long enough: time to buzz.
    func held()
}

/// Turns fingers into mouse actions.
///
/// One finger moves the pointer, or the picture when `direct`. Two fingers scroll or zoom. A tap is
/// a click, a tap with two fingers a right click. Holding still is a right click too, or a drag if
/// the finger then moves.
final class Touches {
    struct Touch {
        var x: Double
        var y: Double
    }

    private enum Phase {
        case idle, pressed, held, sliding, dragging, twoPressed, scrolling, zooming, finished
    }

    /// Fingers point at places of the picture, rather than using the screen as a trackpad.
    var direct = false

    private unowned let hand: Hand
    private let slop: Double
    private var phase = Phase.idle
    private var start = Touch(x: 0, y: 0)
    private var startSpread = 0.0
    private var last = Touch(x: 0, y: 0)
    private var spread = 0.0

    init(hand: Hand, slop: Double) {
        self.hand = hand
        self.slop = slop
    }

    /// Takes the fingers now on the screen, in the order they came.
    func update(_ touches: [Touch]) {
        switch touches.count {
        case 0: lifted()
        case 1: one(touches[0])
        default: two(touches[0], touches[1])
        }
    }

    /// Call when a finger has been down for the time of a long press.
    func hold() {
        guard phase == .pressed else { return }
        phase = .held
        hand.held()
    }

    /// The system took the touch away.
    func cancel() {
        if phase == .dragging { hand.press(.left, down: false) }
        phase = .idle
    }

    private func one(_ touch: Touch) {
        switch phase {
        case .idle:
            begin(touch, spread: 0)
            phase = .pressed
        case .pressed, .held:
            guard hypot(touch.x - start.x, touch.y - start.y) > slop else { return }
            if phase == .held {
                if direct { hand.pointAt(start.x, start.y) }
                hand.press(.left, down: true)
                phase = .dragging
            } else {
                phase = .sliding
            }
            slide(touch)
        case .sliding, .dragging:
            slide(touch)
        case .scrolling, .zooming:
            // One of two fingers was lifted: what is left of the gesture means nothing.
            phase = .finished
        case .twoPressed, .finished:
            break
        }
    }

    private func slide(_ touch: Touch) {
        let dx = touch.x - last.x
        let dy = touch.y - last.y
        last = touch
        if !direct {
            hand.moveBy(dx, dy)
        } else if phase == .dragging {
            hand.pointAt(touch.x, touch.y)
        } else {
            hand.panBy(dx, dy)
        }
    }

    private func two(_ a: Touch, _ b: Touch) {
        let middle = Touch(x: (a.x + b.x) / 2, y: (a.y + b.y) / 2)
        let apart = hypot(a.x - b.x, a.y - b.y)
        switch phase {
        case .idle, .pressed, .held, .sliding:
            begin(middle, spread: apart)
            phase = .twoPressed
            return
        case .dragging:
            hand.press(.left, down: false)
            phase = .finished
        case .twoPressed:
            if abs(apart - startSpread) > slop {
                phase = .zooming
            } else if hypot(middle.x - start.x, middle.y - start.y) > slop {
                if direct { hand.pointAt(start.x, start.y) }
                phase = .scrolling
            }
        case .scrolling, .zooming, .finished:
            break
        }
        if phase == .scrolling {
            hand.scrollBy(middle.x - last.x, middle.y - last.y)
        } else if phase == .zooming {
            if spread > 0 {
                hand.zoomBy(apart / spread, aroundX: middle.x, y: middle.y)
                hand.panBy(middle.x - last.x, middle.y - last.y)
            }
        } else {
            return
        }
        last = middle
        spread = apart
    }

    private func lifted() {
        switch phase {
        case .pressed: click(.left)
        case .held, .twoPressed: click(.right)
        case .dragging: hand.press(.left, down: false)
        default: break
        }
        phase = .idle
    }

    private func click(_ button: MouseButton) {
        if direct { hand.pointAt(start.x, start.y) }
        hand.press(button, down: true)
        hand.press(button, down: false)
    }

    private func begin(_ touch: Touch, spread: Double) {
        start = touch
        startSpread = spread
        last = touch
        self.spread = spread
    }
}
