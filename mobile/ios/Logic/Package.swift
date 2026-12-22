// swift-tools-version:5.9
import PackageDescription

// The app compiles these sources itself. The package is for running their tests: swift test
let package = Package(
    name: "FarviewLogic",
    targets: [
        .target(name: "FarviewLogic", path: "Sources"),
        .testTarget(name: "FarviewLogicTests", dependencies: ["FarviewLogic"], path: "Tests"),
    ]
)
