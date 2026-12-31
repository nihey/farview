import XCTest

@testable import FarviewLogic

final class FrameRateTests: XCTestCase {
    func testMeasuresRollingFpsOverTheWindow() {
        let meter = FpsMeter(window: 4.0)
        XCTAssertEqual(meter.fps(now: 0), 0)
        for i in 0...4 { meter.tick(now: Double(i)) }
        XCTAssertEqual(meter.fps(now: 4.0), 1.0, accuracy: 0.01)
    }

    func testFormatsLiveAndTargetFps() {
        XCTAssertEqual(formatFps(0.0), "0 fps")
        XCTAssertEqual(formatFps(1.76), "1.8 fps")
        XCTAssertEqual(formatFps(24.4), "24 fps")
        XCTAssertEqual(formatTargetFps(nil), "Auto")
        XCTAssertEqual(formatTargetFps(0.5), "0.5")
        XCTAssertEqual(formatTargetFps(15.0), "15")
    }

    func testStepsWatchAndOverviewFpsCleanly() {
        XCTAssertEqual(stepWatchFps(nil, delta: -1), 30.0)
        XCTAssertNil(stepWatchFps(nil, delta: 1))
        XCTAssertEqual(stepWatchFps(10.0, delta: 1), 15.0)
        XCTAssertNil(stepWatchFps(60.0, delta: 1))
        XCTAssertEqual(stepOverviewFps(2.0, delta: 1), 5.0)
        XCTAssertEqual(stepOverviewFps(2.0, delta: -1), 1.0)
        XCTAssertEqual(stepOverviewFps(0.5, delta: -1), 0.5)
        XCTAssertEqual(stepOverviewFps(60.0, delta: 1), 60.0)
    }

    func testPacesFramesAccordingToTargetFps() {
        let pacer = FramePacer()
        XCTAssertTrue(pacer.shouldDraw(now: 1.0, targetFps: 2.0))
        XCTAssertFalse(pacer.shouldDraw(now: 1.2, targetFps: 2.0))
        XCTAssertTrue(pacer.shouldDraw(now: 1.5, targetFps: 2.0))
        XCTAssertTrue(pacer.shouldDraw(now: 1.501, targetFps: nil))
    }

    func testValidatesFpsInput() {
        XCTAssertTrue(parseFpsInput("  ").valid)
        XCTAssertNil(parseFpsInput("  ").value)
        XCTAssertEqual(parseFpsInput("15").value, 15.0)
        XCTAssertFalse(parseFpsInput("0").valid)
        XCTAssertFalse(parseFpsInput("90").valid)
        XCTAssertFalse(parseFpsInput("abc").valid)
    }
}
