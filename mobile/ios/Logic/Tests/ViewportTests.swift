import XCTest

@testable import FarviewLogic

final class ViewportTests: XCTestCase {
    private let phone = Viewport(width: 1000, height: 2000, pictureWidth: 2000, pictureHeight: 1000)

    func testFitsTheWholePictureCentred() {
        XCTAssertEqual(phone.scale, 0.5)
        XCTAssertEqual(phone.left, 0)
        XCTAssertEqual(phone.top, 750)
    }

    func testTurnsATouchIntoAPlaceOnTheComputer() {
        XCTAssertEqual(phone.toPicture(500, 1000), Spot(x: 1000, y: 500))
        XCTAssertEqual(phone.toPicture(0, 750), Spot(x: 0, y: 0))
    }

    func testATouchBesideThePictureLandsOnItsEdge() {
        XCTAssertEqual(phone.toPicture(-10, 0), Spot(x: 0, y: 0))
        XCTAssertEqual(phone.toPicture(5000, 5000), Spot(x: 1999, y: 999))
    }

    func testZoomingKeepsWhatIsUnderTheFingersThere() {
        let before = phone.toPicture(300.2, 900.2)
        let zoomed = phone.zoomed(by: 8, aroundX: 300.2, y: 900.2)
        XCTAssertEqual(zoomed.toPicture(300.2, 900.2), before)
        XCTAssertEqual(zoomed.scale, 4)
    }

    func testZoomStaysBetweenTheWholePictureAndEightTimesThat() {
        XCTAssertEqual(phone.zoomed(by: 0.2, aroundX: 500, y: 1000), phone)
        XCTAssertEqual(phone.zoomed(by: 100, aroundX: 500, y: 1000).scale, phone.scale * 8)
    }

    func testPanningStopsAtTheEdges() {
        let zoomed = phone.zoomed(by: 8, aroundX: 500, y: 1000)
        XCTAssertEqual(zoomed.panned(by: 99999, 99999).left, 0)
        XCTAssertEqual(zoomed.panned(by: 99999, 99999).top, 0)
        let far = zoomed.panned(by: -99999, -99999)
        XCTAssertEqual(far.toPicture(999.9, 1999.9), Spot(x: 1999, y: 999))
    }

    func testFollowsThePointerWhenItLeavesTheScreen() {
        let zoomed = phone.zoomed(by: 8, aroundX: 500, y: 1000)
        let (x, y) = zoomed.following(Spot(x: 1990, y: 990)).toView(Spot(x: 1990, y: 990))
        XCTAssertTrue((0...1000).contains(x) && (0...2000).contains(y), "\(x), \(y)")
        XCTAssertEqual(zoomed.following(zoomed.toPicture(500, 1000)), zoomed)
    }

    func testTurningThePhoneOrANewScreenSizeKeepsTheZoomValid() {
        let zoomed = phone.zoomed(by: 8, aroundX: 0, y: 1000)
        let turned = zoomed.resized(width: 2000, height: 1000)
        XCTAssertEqual(turned.zoom, 8)
        XCTAssertTrue(turned.left <= 0 && turned.top <= 0)
        XCTAssertEqual(zoomed.showing(pictureWidth: 800, pictureHeight: 600).zoom, 1)
        XCTAssertEqual(zoomed.showing(pictureWidth: 2000, pictureHeight: 1000), zoomed)
    }

    func testThePointerKeepsSlowMovementsAndStaysOnThePicture() {
        var pointer = Pointer()
        for _ in 0..<10 { pointer.move(by: 0.3, 0.1, pictureWidth: 100, pictureHeight: 50) }
        XCTAssertEqual(pointer.spot, Spot(x: 3, y: 1))
        pointer.move(by: 999, -999, pictureWidth: 100, pictureHeight: 50)
        XCTAssertEqual(pointer.spot, Spot(x: 99, y: 0))
    }
}
