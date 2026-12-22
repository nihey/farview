import Foundation

/// A place on the computer's screen.
struct Spot: Equatable {
    var x: Int
    var y: Int
}

/// Which part of the computer's picture the phone shows, and how large.
struct Viewport: Equatable {
    private static let maxZoom = 8.0
    private static let followMargin = 0.12

    private(set) var width: Double
    private(set) var height: Double
    let pictureWidth: Int
    let pictureHeight: Int
    /// 1 shows the whole picture.
    private(set) var zoom = 1.0
    private var wantedLeft = 0.0
    private var wantedTop = 0.0

    init(width: Double, height: Double, pictureWidth: Int, pictureHeight: Int) {
        self.width = width
        self.height = height
        self.pictureWidth = pictureWidth
        self.pictureHeight = pictureHeight
    }

    var scale: Double { min(width / Double(pictureWidth), height / Double(pictureHeight)) * zoom }
    var left: Double { placed(wantedLeft, room: width, size: Double(pictureWidth) * scale) }
    var top: Double { placed(wantedTop, room: height, size: Double(pictureHeight) * scale) }

    func toPicture(_ x: Double, _ y: Double) -> Spot {
        Spot(
            x: Int(((x - left) / scale).clamped(0, Double(pictureWidth - 1))),
            y: Int(((y - top) / scale).clamped(0, Double(pictureHeight - 1)))
        )
    }

    func toView(_ spot: Spot) -> (x: Double, y: Double) {
        (left + Double(spot.x) * scale, top + Double(spot.y) * scale)
    }

    /// Zooms around a point of the phone's screen.
    func zoomed(by factor: Double, aroundX x: Double, y: Double) -> Viewport {
        let change = (zoom * factor).clamped(1, Self.maxZoom) / zoom
        if change == 1 { return self }
        var next = self
        next.zoom = zoom * change
        next.wantedLeft = x - (x - left) * change
        next.wantedTop = y - (y - top) * change
        return next.settled()
    }

    func panned(by dx: Double, _ dy: Double) -> Viewport {
        var next = self
        next.wantedLeft = left + dx
        next.wantedTop = top + dy
        return next.settled()
    }

    /// Moves just enough to keep the pointer in sight.
    func following(_ pointer: Spot) -> Viewport {
        let (x, y) = toView(pointer)
        let margin = min(width, height) * Self.followMargin
        let dx = x.clamped(margin, width - margin) - x
        let dy = y.clamped(margin, height - margin) - y
        return dx == 0 && dy == 0 ? self : panned(by: dx, dy)
    }

    func resized(width: Double, height: Double) -> Viewport {
        let middle = toPicture(self.width / 2, self.height / 2)
        var next = self
        next.width = width
        next.height = height
        let (x, y) = next.toView(middle)
        return next.panned(by: width / 2 - x, height / 2 - y)
    }

    func showing(pictureWidth: Int, pictureHeight: Int) -> Viewport {
        if pictureWidth == self.pictureWidth && pictureHeight == self.pictureHeight { return self }
        return Viewport(
            width: width, height: height, pictureWidth: pictureWidth, pictureHeight: pictureHeight
        )
    }

    private func settled() -> Viewport {
        var next = self
        next.wantedLeft = zoom == 1 ? 0 : left
        next.wantedTop = zoom == 1 ? 0 : top
        return next
    }

    /// Centred when smaller than the screen, otherwise without a gap at either edge.
    private func placed(_ wanted: Double, room: Double, size: Double) -> Double {
        size <= room ? (room - size) / 2 : wanted.clamped(room - size, 0)
    }
}

/// The pointer in trackpad use. Keeps fractions, so slow movements are not lost.
struct Pointer {
    private var x = 0.0
    private var y = 0.0

    var spot: Spot { Spot(x: Int(x.rounded()), y: Int(y.rounded())) }

    mutating func move(to spot: Spot) {
        x = Double(spot.x)
        y = Double(spot.y)
    }

    mutating func move(by dx: Double, _ dy: Double, pictureWidth: Int, pictureHeight: Int) {
        x = (x + dx).clamped(0, Double(pictureWidth - 1))
        y = (y + dy).clamped(0, Double(pictureHeight - 1))
    }
}

extension Double {
    fileprivate func clamped(_ low: Double, _ high: Double) -> Double { min(max(self, low), high) }
}
