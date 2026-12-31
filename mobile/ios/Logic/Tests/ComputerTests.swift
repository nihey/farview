import XCTest

@testable import FarviewLogic

final class PairingTests: XCTestCase {
    private let fingerprint = Array(repeating: "ab", count: 32).joined(separator: ":")
    private var code: String {
        """
        {"farview":1,"name":"Linux laptop","hosts":["192.0.2.7","100.64.0.10"],
         "port":3389,"username":"farview","password":"p\\"1","keyboard":"br","monitors":3,"certificate":"\(fingerprint)"}
        """
    }

    private func replaced(_ old: String, _ new: String) -> Pairing? {
        XCTAssertTrue(code.contains(old), old)
        return Pairing(code: code.replacingOccurrences(of: old, with: new))
    }

    func testReadsACodeFromTheFarviewCommand() throws {
        let pairing = try XCTUnwrap(Pairing(code: code))
        XCTAssertEqual(pairing.name, "Linux laptop")
        XCTAssertEqual(pairing.hosts, ["192.0.2.7", "100.64.0.10"])
        XCTAssertEqual(pairing.port, 3389)
        XCTAssertEqual(pairing.username, "farview")
        XCTAssertEqual(pairing.password, "p\"1")
        XCTAssertEqual(pairing.keyboard, "br")
        XCTAssertEqual(pairing.monitors, 3)
        XCTAssertEqual(pairing.certificate, fingerprint)
    }

    func testKeyboardPortMonitorsAndCertificateCanBeLeftOut() throws {
        let short = #"{"farview":1,"name":"A","hosts":["192.0.2.7"],"username":"u","password":"p"}"#
        let pairing = try XCTUnwrap(Pairing(code: short))
        XCTAssertEqual(pairing.port, 3389)
        XCTAssertEqual(pairing.monitors, 1)
        XCTAssertNil(pairing.keyboard)
        XCTAssertNil(pairing.certificate)
    }

    func testOtherCodesAreNotOurs() {
        for other in ["https://example.com", "{}", "", "[1]"] { XCTAssertNil(Pairing(code: other), other) }
        XCTAssertNil(replaced(#""farview":1"#, #""farview":2"#))
    }

    func testBrokenValuesAreRefused() {
        XCTAssertNil(replaced("3389", "0"))
        XCTAssertNil(replaced("3389", "70000"))
        XCTAssertNil(replaced(#"["192.0.2.7","100.64.0.10"]"#, "[]"))
        XCTAssertNil(replaced(#"["192.0.2.7","100.64.0.10"]"#, #"[" "]"#))
        XCTAssertNil(replaced(fingerprint, "ab:cd"))
        XCTAssertNil(replaced(#""monitors":3"#, #""monitors":0"#))
        XCTAssertNil(replaced(#""monitors":3"#, #""monitors":2147483647"#))
        XCTAssertNil(replaced("3389", "65534"), "the third monitor has no port")
        XCTAssertNil(replaced(#""monitors":3"#, #""monitors":3,"fps":0"#))
        XCTAssertNil(replaced(#""monitors":3"#, #""monitors":3,"fps":99"#))
    }

    func testReadsOptionalFps() throws {
        let pairing = try XCTUnwrap(replaced(#""monitors":3"#, #""monitors":3,"fps":15"#))
        XCTAssertEqual(pairing.fps, 15.0)
    }

    func testReadsMultiComputerPairingBundle() throws {
        let bundle = """
        {"farview":1,"computers":[
            {"name":"Office","hosts":["100.64.0.10"],"port":3389,"username":"u","password":"p","monitors":3,"certificate":"\(fingerprint)"},
            {"name":"Lab","hosts":["100.64.0.11"],"username":"u2","password":"p2","fps":2}
        ]}
        """
        let pairings = try XCTUnwrap(Pairing.readAll(code: bundle))
        XCTAssertEqual(pairings.count, 2)
        XCTAssertEqual(pairings[0].name, "Office")
        XCTAssertEqual(pairings[0].monitors, 3)
        XCTAssertEqual(pairings[1].name, "Lab")
        XCTAssertEqual(pairings[1].fps, 2.0)
        XCTAssertEqual(Pairing.readAll(code: code), [try XCTUnwrap(Pairing(code: code))])
        XCTAssertNil(Pairing.readAll(code: #"{"farview":1,"computers":[]}"#))
        XCTAssertNil(Pairing.readAll(code: #"{"farview":2,"computers":[{"name":"A","hosts":["100.64.0.10"],"username":"u","password":"p"}]}"#))
    }

    func testReadsBundleWithHubPairingInfo() throws {
        let bundle = """
        {"farview":1,"computers":[
            {"name":"Office","hosts":["100.64.0.10"],"port":3389,"username":"u","password":"p","monitors":2,"certificate":"\(fingerprint)"}
        ],"hub":{"name":"Hub","hosts":["100.64.0.10"],"port":3399,"token":"tok123","certificate":"\(fingerprint)"}}
        """
        let payload = try XCTUnwrap(Pairing.readPayload(code: bundle))
        XCTAssertEqual(payload.computers.count, 1)
        XCTAssertEqual(payload.hub?.name, "Hub")
        XCTAssertEqual(payload.hub?.port, 3399)
        XCTAssertEqual(payload.hub?.token, "tok123")
        XCTAssertEqual(payload.hub?.certificate, fingerprint)
        let hubOnly = """
        {"farview":1,"computers":[],"hub":{"name":"Hub","hosts":["100.64.0.10"],"token":"tok123","certificate":"\(fingerprint)"}}
        """
        XCTAssertEqual(Pairing.readPayload(code: hubOnly)?.hub?.name, "Hub")
        XCTAssertNil(Pairing.readPayload(code: hubOnly.replacingOccurrences(of: fingerprint, with: "bad")))
    }

    func testBecomesAComputer() throws {
        let computer = Computer(try XCTUnwrap(Pairing(code: code)), known: [], country: "US")
        XCTAssertEqual(computer.name, "Linux laptop")
        XCTAssertEqual(computer.keyboard, "br")
        XCTAssertEqual(computer.monitors, 3)
        XCTAssertEqual(computer.certificate, fingerprint)
    }

    func testScanningAComputerAgainUpdatesIt() throws {
        let pairing = try XCTUnwrap(Pairing(code: code))
        let same = Computer(name: "Old", hosts: ["100.64.0.10"], username: "old")
        var other = same
        other.id = UUID()
        other.port = 3390
        XCTAssertEqual(Computer(pairing, known: [other, same], country: "US").id, same.id)
        XCTAssertNotEqual(Computer(pairing, known: [other], country: "US").id, other.id)
    }

    func testAnUnknownKeyboardFallsBackToTheOneOfTheCountry() throws {
        let pairing = try XCTUnwrap(replaced(#""br""#, #""xx""#))
        XCTAssertEqual(Computer(pairing, known: [], country: "DE").keyboard, "de")
        XCTAssertEqual(Computer(pairing, known: [], country: "JP").keyboard, "us")
    }
}

final class ComputerTests: XCTestCase {
    func testReadsAComputerSavedBeforeThereWereMonitors() throws {
        let saved = #"""
            {"id":"6F1D2C9A-3B7E-4E57-9C1B-2A7D7C0E5F10","name":"A","hosts":["192.0.2.7"],
             "username":"u","port":3390,"keyboard":"br"}
            """#
        let computer = try JSONDecoder().decode(Computer.self, from: Data(saved.utf8))
        XCTAssertEqual(computer.port, 3390)
        XCTAssertEqual(computer.monitors, 1)
        XCTAssertNil(computer.certificate)
    }

    func testKeepsTheMonitorsWhenSaved() throws {
        let computer = Computer(name: "A", hosts: ["192.0.2.7"], username: "u", monitors: 3)
        let saved = try JSONEncoder().encode(computer)
        XCTAssertEqual(try JSONDecoder().decode(Computer.self, from: saved), computer)
    }

    func testEachMonitorHasItsOwnPort() {
        let computer = Computer(name: "A", hosts: ["192.0.2.7"], username: "u", port: 3390, monitors: 2)
        XCTAssertEqual(computer.showing(monitor: 1), computer)
        XCTAssertEqual(computer.showing(monitor: 2).port, 3391)
    }

    func testGoesAroundTheMonitors() {
        let computer = Computer(name: "A", hosts: ["192.0.2.7"], username: "u", monitors: 3)
        XCTAssertEqual([1, 2, 3].map(computer.monitor(after:)), [2, 3, 1])
    }

    func testFindsTheAddressesInWhatWasTyped() {
        XCTAssertEqual(
            hosts(in: " 192.0.2.7, office.example;100.64.0.10\n"),
            ["192.0.2.7", "office.example", "100.64.0.10"])
        XCTAssertEqual(hosts(in: " , "), [])
    }

    func testComparesCertificates() {
        XCTAssertEqual(Trust(accepted: nil, offered: "ab"), .new)
        XCTAssertEqual(Trust(accepted: "AB:CD", offered: "ab:cd"), .known)
        XCTAssertEqual(Trust(accepted: "ab:cd", offered: "ab:ce"), .changed)
    }

    func testEveryLayoutOfTheLibraryHasAName() throws {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../core/keymaps.c").standardized
        let source = try String(contentsOf: file, encoding: .utf8)
        let table = try XCTUnwrap(source.components(separatedBy: "fv_keymaps[] = {").last)
        let codes = table.components(separatedBy: "{\"").dropFirst().map { $0.prefix { $0 != "\"" } }
        XCTAssertEqual(layouts.map(\.code), codes.map(String.init))
    }
}
