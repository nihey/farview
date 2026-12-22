import XCTest

@testable import FarviewLogic

final class TouchesTests: XCTestCase {
    private final class Record: Hand {
        var log: [String] = []
        func moveBy(_ dx: Double, _ dy: Double) { log.append("move \(Int(dx)) \(Int(dy))") }
        func pointAt(_ x: Double, _ y: Double) { log.append("point \(Int(x)) \(Int(y))") }
        func press(_ button: MouseButton, down: Bool) { log.append("\(button) \(down ? "down" : "up")") }
        func scrollBy(_ dx: Double, _ dy: Double) { log.append("scroll \(Int(dx)) \(Int(dy))") }
        func zoomBy(_ factor: Double, aroundX x: Double, y: Double) { log.append("zoom \(factor)") }
        func panBy(_ dx: Double, _ dy: Double) { log.append("pan \(Int(dx)) \(Int(dy))") }
        func held() { log.append("held") }
    }

    private enum Step {
        case fingers([(Double, Double)])
        case hold
        case cancel
    }

    private func at(_ points: (Double, Double)...) -> Step { .fingers(points) }

    private func log(direct: Bool, _ steps: [Step]) -> [String] {
        let hand = Record()
        let touches = Touches(hand: hand, slop: 10)
        touches.direct = direct
        for step in steps {
            switch step {
            case .fingers(let points): touches.update(points.map { .init(x: $0.0, y: $0.1) })
            case .hold: touches.hold()
            case .cancel: touches.cancel()
            }
        }
        return hand.log
    }

    func testATapOnTheTrackpadClicksWhereThePointerIs() {
        XCTAssertEqual(log(direct: false, [at((50, 50)), at((52, 51)), at()]), ["left down", "left up"])
    }

    func testADirectTapGoesToThatPlaceFirst() {
        XCTAssertEqual(log(direct: true, [at((50, 60)), at()]), ["point 50 60", "left down", "left up"])
    }

    func testSlidingOnTheTrackpadMovesThePointerWithoutClicking() {
        XCTAssertEqual(
            log(direct: false, [at((50, 50)), at((70, 50)), at((75, 45)), at()]),
            ["move 20 0", "move 5 -5"]
        )
    }

    func testSlidingDirectlyPansThePicture() {
        XCTAssertEqual(log(direct: true, [at((50, 50)), at((80, 50)), at()]), ["pan 30 0"])
    }

    func testHoldingStillAndLettingGoIsARightClick() {
        XCTAssertEqual(
            log(direct: true, [at((50, 50)), .hold, at()]),
            ["held", "point 50 50", "right down", "right up"]
        )
    }

    func testHoldingAndThenSlidingDrags() {
        XCTAssertEqual(
            log(direct: false, [at((50, 50)), .hold, at((70, 50)), at((80, 50)), at()]),
            ["held", "left down", "move 20 0", "move 10 0", "left up"]
        )
    }

    func testADirectDragStartsWhereTheFingerWas() {
        XCTAssertEqual(
            log(direct: true, [at((50, 50)), .hold, at((70, 50)), at()]),
            ["held", "point 50 50", "left down", "point 70 50", "left up"]
        )
    }

    func testHoldingAfterMovingDoesNothing() {
        XCTAssertEqual(log(direct: false, [at((50, 50)), at((70, 50)), .hold, at()]), ["move 20 0"])
    }

    func testATapWithTwoFingersIsARightClick() {
        XCTAssertEqual(
            log(direct: false, [at((50, 50)), at((50, 50), (90, 50)), at((50, 50)), at()]),
            ["right down", "right up"]
        )
    }

    func testADirectTapWithTwoFingersClicksBetweenThem() {
        XCTAssertEqual(
            log(direct: true, [at((50, 50), (90, 50)), at()]),
            ["point 70 50", "right down", "right up"]
        )
    }

    func testTwoFingersTogetherScroll() {
        XCTAssertEqual(
            log(
                direct: false, [at((50, 50), (90, 50)), at((50, 70), (90, 70)), at((50, 75), (90, 75)), at()]),
            ["scroll 0 20", "scroll 0 5"]
        )
    }

    func testTwoFingersDirectlyScrollWhatIsUnderThem() {
        XCTAssertEqual(
            log(direct: true, [at((50, 50), (90, 50)), at((50, 70), (90, 70))]),
            ["point 70 50", "scroll 0 20"]
        )
    }

    func testTwoFingersApartZoomAndKeepToIt() {
        XCTAssertEqual(
            log(
                direct: false,
                [at((50, 50), (100, 50)), at((25, 50), (125, 50)), at((35, 50), (135, 50)), at()]),
            ["zoom 2.0", "pan 0 0", "zoom 1.0", "pan 10 0"]
        )
    }

    func testLiftingOneOfTwoFingersDoesNotJumpThePointer() {
        XCTAssertEqual(
            log(
                direct: false,
                [at((50, 50), (90, 50)), at((50, 80), (90, 80)), at((50, 80)), at((50, 200)), at()]),
            ["scroll 0 30"]
        )
    }

    func testASecondFingerEndsADrag() {
        XCTAssertEqual(
            log(direct: false, [at((50, 50)), .hold, at((70, 50)), at((70, 50), (90, 50)), at()]),
            ["held", "left down", "move 20 0", "left up"]
        )
    }

    func testCancellingLetsGoOfTheButtonAndNeverClicks() {
        XCTAssertEqual(log(direct: false, [at((50, 50)), .hold, at((70, 50)), .cancel]).last, "left up")
        XCTAssertEqual(log(direct: false, [at((50, 50)), .cancel, at()]), [])
    }
}
