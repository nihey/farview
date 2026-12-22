import XCTest

/// Uses the app as a person would, against the private desktop of mobile/tools/test-desktop.sh.
/// AGENTS.md tells how to run it. Without that desktop it is skipped.
final class FarviewUITests: XCTestCase {
    private let app = XCUIApplication()

    func testAddsAComputerTypesInItAndRemovesIt() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let password = environment["FARVIEW_PASSWORD"] else {
            throw XCTSkip("FARVIEW_PASSWORD is not set")
        }
        continueAfterFailure = false
        app.launch()

        tap("Type it in")
        fill(app.textFields["Name"], "UI test")
        fill(app.textFields["Addresses"], "127.0.0.1")
        fill(app.textFields["User name"], "test")
        fill(app.secureTextFields["Password"], password)
        tap("Save")

        let computer = app.buttons["UI test, Ready"]
        XCTAssertTrue(computer.waitForExistence(timeout: 15), "the computer does not answer")
        computer.tap()
        tap("Connect")
        tap("Keyboard")
        tap("Ctrl")
        app.typeText("a")
        app.typeText("ação")

        tap("Close")
        app.alerts.buttons["Close"].tap()
        XCTAssertTrue(computer.waitForExistence(timeout: 15))
        tap("Edit")
        tap("Remove computer")
        app.alerts.buttons["Remove"].tap()
        XCTAssertTrue(app.buttons["Type it in"].waitForExistence(timeout: 5))
        XCTAssertFalse(computer.exists)
    }

    private func tap(_ name: String) {
        let button = app.buttons[name].firstMatch
        // It may exist before it can be touched, as right after unlocking.
        let ready = expectation(for: NSPredicate(format: "isHittable == true"), evaluatedWith: button)
        wait(for: [ready], timeout: 15)
        button.tap()
    }

    private func fill(_ field: XCUIElement, _ text: String) {
        XCTAssertTrue(field.waitForExistence(timeout: 5), "no field for \(field)")
        field.tap()
        app.typeText(text)
    }
}
