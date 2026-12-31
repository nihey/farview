import SwiftUI

/// The computer's picture. Fingers on it work the computer's mouse.
struct Screen: UIViewRepresentable {
    let remote: RemoteSession
    let picture: Picture
    let direct: Bool
    var targetFps: Double? = nil
    var onFrame: (() -> Void)? = nil

    func makeUIView(context: Context) -> ScreenView { ScreenView(remote) }

    func updateUIView(_ view: ScreenView, context: Context) {
        view.direct = direct
        view.targetFps = targetFps
        view.onFrame = onFrame
        view.show(picture)
    }
}

final class ScreenView: UIView, Hand {
    private static let trackpadSpeed = 1.4
    private static let wheelPerPoint = 120.0 / 40
    /// Enlarged this much, sharp pixels read better than blurred ones.
    private static let sharpScale = 3.0
    private static let slop = 10.0
    private static let longPress = 0.5

    private let remote: RemoteSession
    private lazy var touches = Touches(hand: self, slop: Self.slop)
    private let buzz = UIImpactFeedbackGenerator(style: .medium)
    private let pictureLayer = CALayer()
    private let arrow = CAShapeLayer()
    private var picture: Picture?
    private var viewport: Viewport?
    private var pointer = Pointer()
    private var fingers: [UITouch] = []
    private var holding: Timer?
    private var frames: CADisplayLink?
    private let pacer = FramePacer()
    private var wheel = (x: 0.0, y: 0.0)

    var targetFps: Double?
    var onFrame: (() -> Void)?

    var direct: Bool {
        get { touches.direct }
        set {
            touches.direct = newValue
            place()
        }
    }

    init(_ remote: RemoteSession) {
        self.remote = remote
        super.init(frame: .zero)
        backgroundColor = .black
        clipsToBounds = true
        isMultipleTouchEnabled = true
        isAccessibilityElement = true
        accessibilityLabel = String(localized: "Screen of the computer")
        accessibilityTraits = .allowsDirectInteraction

        // The usual arrow, 12 by 19 points, with its tip at 0, 0.
        let shape = UIBezierPath()
        shape.move(to: .zero)
        for (x, y) in [(0, 17), (4, 13.2), (6.6, 19), (9.2, 17.8), (6.7, 12.2), (12, 12)] {
            shape.addLine(to: CGPoint(x: x, y: y))
        }
        shape.close()
        arrow.path = shape.cgPath
        arrow.fillColor = UIColor.white.cgColor
        arrow.strokeColor = UIColor.black.cgColor
        arrow.lineWidth = 1.5
        arrow.lineJoin = .round
        layer.addSublayer(pictureLayer)
        layer.addSublayer(arrow)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not used") }

    func show(_ picture: Picture) {
        if self.picture === picture { return }
        self.picture = picture
        viewport =
            viewport?.showing(pictureWidth: picture.width, pictureHeight: picture.height) ?? fitted()
        pointer.move(to: Spot(x: picture.width / 2, y: picture.height / 2))
        place()
    }

    private func fitted() -> Viewport? {
        guard let picture, bounds.width > 0, bounds.height > 0 else { return nil }
        return Viewport(
            width: bounds.width, height: bounds.height, pictureWidth: picture.width,
            pictureHeight: picture.height)
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        if bounds.width == 0 || bounds.height == 0 { return }
        if viewport?.width == bounds.width && viewport?.height == bounds.height { return }
        viewport = viewport?.resized(width: bounds.width, height: bounds.height) ?? fitted()
        if !direct { viewport = viewport?.following(pointer.spot) }
        place()
    }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        // The link holds on to its target, so it lives only as long as the view is shown.
        frames?.invalidate()
        frames = nil
        if window == nil { return }
        frames = CADisplayLink(target: self, selector: #selector(nextFrame))
        frames?.add(to: .main, forMode: .common)
    }

    @objc private func nextFrame() {
        let now = CACurrentMediaTime()
        guard pacer.shouldDraw(now: now, targetFps: targetFps) else { return }
        guard let image = picture?.ifChanged() else { return }
        still { pictureLayer.contents = image }
        onFrame?()
    }

    private func place() {
        guard let view = viewport else { return }
        still {
            pictureLayer.frame = CGRect(
                x: view.left, y: view.top, width: Double(view.pictureWidth) * view.scale,
                height: Double(view.pictureHeight) * view.scale)
            let enlarged = view.scale * traitCollection.displayScale
            pictureLayer.magnificationFilter = enlarged < Self.sharpScale ? .linear : .nearest
            let (x, y) = view.toView(pointer.spot)
            arrow.position = CGPoint(x: x, y: y)
            arrow.isHidden = direct
        }
    }

    /// Changes layers without the animation they would have.
    private func still(_ change: () -> Void) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        change()
        CATransaction.commit()
    }

    // MARK: Fingers

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        fingers += touches
        holding?.invalidate()
        if fingers.count == 1 {
            buzz.prepare()
            holding = .scheduledTimer(withTimeInterval: Self.longPress, repeats: false) { [weak self] _ in
                self?.touches.hold()
            }
        }
        update()
    }

    override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) { update() }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        holding?.invalidate()
        fingers.removeAll(where: touches.contains)
        update()
    }

    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) {
        holding?.invalidate()
        fingers.removeAll()
        self.touches.cancel()
    }

    private func update() {
        touches.update(
            fingers.map { finger in
                let place = finger.location(in: self)
                return .init(x: place.x, y: place.y)
            })
    }

    // MARK: What they do

    func moveBy(_ dx: Double, _ dy: Double) {
        guard let view = viewport else { return }
        let speed = Self.trackpadSpeed / view.scale
        pointer.move(
            by: dx * speed, dy * speed, pictureWidth: view.pictureWidth,
            pictureHeight: view.pictureHeight)
        viewport = view.following(pointer.spot)
        moved()
    }

    func pointAt(_ x: Double, _ y: Double) {
        guard let view = viewport else { return }
        pointer.move(to: view.toPicture(x, y))
        moved()
    }

    private func moved() {
        remote.move(to: pointer.spot)
        place()
    }

    func press(_ button: MouseButton, down: Bool) {
        remote.press(button, down: down, at: pointer.spot)
    }

    func scrollBy(_ dx: Double, _ dy: Double) {
        // The page follows the fingers, so a wheel turns the other way sideways.
        wheel.x -= dx * Self.wheelPerPoint
        wheel.y += dy * Self.wheelPerPoint
        let (x, y) = (Int(wheel.x), Int(wheel.y))
        if x == 0 && y == 0 { return }
        wheel.x -= Double(x)
        wheel.y -= Double(y)
        // The computer scrolls what is under its pointer, which may not have moved yet.
        remote.move(to: pointer.spot)
        remote.scroll(horizontal: x, vertical: y)
    }

    func zoomBy(_ factor: Double, aroundX x: Double, y: Double) {
        viewport = viewport?.zoomed(by: factor, aroundX: x, y: y)
        place()
    }

    func panBy(_ dx: Double, _ dy: Double) {
        viewport = viewport?.panned(by: dx, dy)
        place()
    }

    func held() { buzz.impactOccurred() }
}
