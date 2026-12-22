import XCTest

@testable import FarviewLogic

final class RemoteKeyboardTests: XCTestCase {
    private final class Record: Keys {
        var log: [String] = []
        func key(_ scancode: Int, down: Bool) {
            log.append("\(String(scancode, radix: 16)) \(down ? "down" : "up")")
        }
        func type(_ text: String) -> Int {
            log.append("type \(text)")
            return text.filter { $0 == "€" }.count
        }
    }

    private let record = Record()
    private lazy var keyboard = RemoteKeyboard(record)

    func testTypingSendsTheTextAndTellsHowManyCharactersAreMissing() {
        XCTAssertEqual(keyboard.type("hi"), 0)
        XCTAssertEqual(keyboard.type("€a€"), 2)
        XCTAssertEqual(record.log, ["type hi", "type €a€"])
    }

    func testAModifierIsHeldForTheNextKeyOnly() {
        keyboard.toggle(.control)
        XCTAssertEqual(keyboard.armed, [.control])
        _ = keyboard.type("c")
        _ = keyboard.type("d")
        XCTAssertEqual(record.log, ["1d down", "type c", "1d up", "type d"])
        XCTAssertEqual(keyboard.armed, [])
    }

    func testModifiersCombineAndLetGoInReverseOrder() {
        keyboard.toggle(.control)
        keyboard.toggle(.alt)
        keyboard.tap(.delete)
        XCTAssertEqual(record.log, ["1d down", "38 down", "153 down", "153 up", "38 up", "1d up"])
    }

    func testTappingAnArmedModifierAgainPressesItAlone() {
        keyboard.toggle(.command)
        keyboard.toggle(.command)
        XCTAssertEqual(record.log, ["15b down", "15b up"])
        XCTAssertEqual(keyboard.armed, [])
    }

    func testPastingIsControlAndVWhateverWasArmed() {
        keyboard.toggle(.control)
        keyboard.paste()
        XCTAssertEqual(record.log, ["1d down", "type v", "1d up"])
        XCTAssertEqual(keyboard.armed, [])
    }

    func testPastingInATerminalKeepsShift() {
        keyboard.toggle(.shift)
        keyboard.paste()
        XCTAssertEqual(record.log, ["1d down", "2a down", "type v", "2a up", "1d up"])
    }

    func testFunctionKeysHaveTheirScanCodes() {
        XCTAssertEqual(Key.functionKeys.map(\.rawValue), Array(0x3B...0x44) + [0x57, 0x58])
    }
}
