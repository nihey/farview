import AVFoundation
import SwiftUI

struct ScanScreen: View {
    let visible: Bool
    let found: (PairingPayload) -> Void
    let typeIn: () -> Void
    let back: () -> Void
    @State private var allowed = AVCaptureDevice.authorizationStatus(for: .video) != .denied
    @State private var other = false

    var body: some View {
        NavigationStack {
            VStack(alignment: .leading, spacing: 20) {
                Text(text).foregroundStyle(.secondary)
                ZStack {
                    RoundedRectangle(cornerRadius: 16).fill(Color.black)
                    if visible && allowed {
                        CodeCamera { code in
                            if let payload = Pairing.readPayload(code: code) { found(payload) } else { other = true }
                        }
                        .clipShape(RoundedRectangle(cornerRadius: 16))
                    }
                }
                Button("Type it in", action: typeIn).buttonStyle(.bordered).controlSize(.large)
            }
            .padding(20)
            .background(Color.page.ignoresSafeArea())
            .navigationTitle("Scan the code")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel", action: back) }
            }
        }
        .task { allowed = await AVCaptureDevice.requestAccess(for: .video) }
    }

    private var text: LocalizedStringKey {
        if !allowed {
            "Scanning needs the camera. You can allow it in Settings, or type the computer in."
        } else if other {
            "This is not a farview code."
        } else {
            "Run “farview --\u{2060}pair” to add all computers at once (or pass one computer’s name), and point the camera at the code."
        }
    }
}

/// Shows the camera and reports the text of every QR code it sees.
private struct CodeCamera: UIViewRepresentable {
    let read: (String) -> Void

    func makeUIView(context: Context) -> CameraView { CameraView() }

    func updateUIView(_ view: CameraView, context: Context) { view.read = read }

    static func dismantleUIView(_ view: CameraView, coordinator: ()) { view.stop() }
}

private final class CameraView: UIView, AVCaptureMetadataOutputObjectsDelegate {
    var read: (String) -> Void = { _ in }
    private let session = AVCaptureSession()
    /// Starting and stopping the camera take a while.
    private let queue = DispatchQueue(label: "camera")

    override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
    private var preview: AVCaptureVideoPreviewLayer? { layer as? AVCaptureVideoPreviewLayer }

    init() {
        super.init(frame: .zero)
        preview?.session = session
        preview?.videoGravity = .resizeAspectFill
        guard let camera = AVCaptureDevice.default(for: .video),
            let input = try? AVCaptureDeviceInput(device: camera), session.canAddInput(input)
        else { return }
        session.addInput(input)
        let output = AVCaptureMetadataOutput()
        session.addOutput(output)
        output.setMetadataObjectsDelegate(self, queue: .main)
        output.metadataObjectTypes = [.qr]
        queue.async { [session] in session.startRunning() }
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not used") }

    func stop() {
        read = { _ in }
        queue.async { [session] in session.stopRunning() }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard let connection = preview?.connection, connection.isVideoOrientationSupported else { return }
        switch window?.windowScene?.interfaceOrientation {
        case .landscapeLeft: connection.videoOrientation = .landscapeLeft
        case .landscapeRight: connection.videoOrientation = .landscapeRight
        case .portraitUpsideDown: connection.videoOrientation = .portraitUpsideDown
        default: connection.videoOrientation = .portrait
        }
    }

    func metadataOutput(
        _ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject],
        from connection: AVCaptureConnection
    ) {
        for case let code as AVMetadataMachineReadableCodeObject in objects {
            if let text = code.stringValue { read(text) }
        }
    }
}
