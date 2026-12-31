import CryptoKit
import Foundation
import Security
import UIKit

struct HubStats: Codable, Equatable {
    var text: String = ""
    var severity: String = "ok"
}

struct HubTarget: Codable, Equatable, Identifiable {
    var id: String
    var name: String
    var protocolName: String
    var monitors: Int = 1
    var controllable: Bool = false
    var fps: Double?
    var stats: HubStats?

    private enum CodingKeys: String, CodingKey {
        case id, name, monitors, controllable, fps, stats
        case protocolName = "protocol"
    }
}

private struct HubTargetsResponse: Decodable {
    let targets: [HubTarget]
}

struct HubFrame {
    let image: UIImage
    let width: Int
    let height: Int
    let controllable: Bool
}

/// Authenticated HTTPS client pinned to the hub's TLS SHA-256 certificate fingerprint.
final class HubClient {
    let hub: HubConfig
    private let token: String
    private let session: URLSession
    private var activeHost: String?

    init(hub: HubConfig, token: String) {
        self.hub = hub
        self.token = token
        let delegate = PinnedTrustDelegate(fingerprint: hub.certificate)
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 12
        self.session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
    }

    private func host() async -> String? {
        if let activeHost { return activeHost }
        let found = await reachableHost(of: hub)
        activeHost = found
        return found
    }

    func fetchTargets() async -> [HubTarget]? {
        guard let h = await host(), let url = URL(string: "https://\(h):\(hub.port)/api/targets")
        else { return nil }
        var req = URLRequest(url: url)
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        do {
            let (data, resp) = try await session.data(for: req)
            guard (resp as? HTTPURLResponse)?.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(HubTargetsResponse.self, from: data).targets
        } catch {
            activeHost = nil
            return nil
        }
    }

    func fetchScreen(id: String, monitor: Int = 1, maxW: Int = 720, maxH: Int = 720) async
        -> Result<HubFrame, Error>
    {
        guard let h = await host(),
            let encoded = id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed),
            let url = URL(
                string: "https://\(h):\(hub.port)/api/screen/\(encoded)?monitor=\(monitor)&max_w=\(maxW)&max_h=\(maxH)"
            )
        else {
            return .failure(NSError(domain: "FarviewHub", code: 1, userInfo: [NSLocalizedDescriptionKey: "Hub is not reachable"]))
        }
        var req = URLRequest(url: url)
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        do {
            let (data, resp) = try await session.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else {
                let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
                return .failure(NSError(domain: "FarviewHub", code: code, userInfo: [NSLocalizedDescriptionKey: "Unavailable"]))
            }
            guard let image = UIImage(data: data) else {
                return .failure(NSError(domain: "FarviewHub", code: 2, userInfo: [NSLocalizedDescriptionKey: "Could not decode image"]))
            }
            let ow = Int(http.value(forHTTPHeaderField: "X-Farview-Width") ?? "") ?? Int(image.size.width)
            let oh = Int(http.value(forHTTPHeaderField: "X-Farview-Height") ?? "") ?? Int(image.size.height)
            let ctrl = http.value(forHTTPHeaderField: "X-Farview-Control") == "1"
            return .success(HubFrame(image: image, width: ow, height: oh, controllable: ctrl))
        } catch {
            activeHost = nil
            return .failure(error)
        }
    }

    func sendControl(id: String, payload: [String: Any]) async {
        guard let h = await host(),
            let encoded = id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed),
            let url = URL(string: "https://\(h):\(hub.port)/api/control/\(encoded)"),
            let body = try? JSONSerialization.data(withJSONObject: payload)
        else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        _ = try? await session.data(for: req)
    }
}

private final class PinnedTrustDelegate: NSObject, URLSessionDelegate {
    private let expected: String

    init(fingerprint: String) {
        self.expected = fingerprint.lowercased()
    }

    func urlSession(
        _ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
            let trust = challenge.protectionSpace.serverTrust,
            let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate],
            let leaf = chain.first
        else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        let der = SecCertificateCopyData(leaf) as Data
        let digest = SHA256.hash(data: der)
        let actual = digest.map { String(format: "%02x", $0) }.joined(separator: ":")
        if actual == expected {
            completionHandler(.useCredential, URLCredential(trust: trust))
        } else {
            completionHandler(.cancelAuthenticationChallenge, nil)
        }
    }
}
