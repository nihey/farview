import SwiftUI

private let lookAgain = Duration.seconds(10)

/// The app after unlocking. Everything is one view at a time, so that the curtain hides it all.
struct HomeScreen: View {
    private enum Place {
        case list
        case overview
        case scan
        case edit(Computer?)
        case watch(Computer.ID, monitor: Int)
        case hubWatch(HubTarget)
    }

    @ObservedObject var computers: Computers
    let visible: Bool
    @State private var place = Place.list
    @State private var hubTargets: [HubTarget] = []

    private var hubClient: HubClient? {
        guard let hub = computers.hub, let token = computers.tokenOfHub() else { return nil }
        return HubClient(hub: hub, token: token)
    }

    private var extraHubTargets: [HubTarget] {
        let directNames = Set(computers.all.map { $0.name.lowercased() })
        return hubTargets.filter { $0.protocolName != "rdp" || !directNames.contains($0.name.lowercased()) }
    }

    private var statsByName: [String: HubStats] {
        Dictionary(
            uniqueKeysWithValues: hubTargets.compactMap { t in
                t.stats.map { (t.name.lowercased(), $0) }
            }
        )
    }

    var body: some View {
        content
            .alert("This could not be saved.", isPresented: $computers.failed) {
            } message: {
                Text("The device may be out of space.")
            }
            .task(id: "\(computers.hub?.certificate ?? ""):\(visible)") {
                guard visible, let client = hubClient else { return }
                while !Task.isCancelled {
                    if let targets = await client.fetchTargets() {
                        hubTargets = targets
                    }
                    try? await Task.sleep(for: .seconds(8))
                }
            }
    }

    @ViewBuilder private var content: some View {
        switch place {
        case .list:
            ComputerList(
                computers: computers.all,
                extraHubTargets: extraHubTargets,
                statsByName: statsByName,
                hubName: computers.hub?.name,
                visible: visible,
                open: { place = .watch($0.id, monitor: 1) },
                openHub: { place = .hubWatch($0) },
                edit: { place = .edit($0) },
                overview: { place = .overview },
                scan: { place = .scan },
                typeIn: { place = .edit(nil) })
        case .overview:
            if visible {
                OverviewScreen(
                    computers: computers.all,
                    hubClient: hubClient,
                    extraHubTargets: extraHubTargets,
                    statsByName: statsByName,
                    passwordOf: computers.password(of:),
                    open: { computer, monitor in place = .watch(computer.id, monitor: monitor) },
                    openHub: { target in place = .hubWatch(target) },
                    back: { place = .list })
            }
        case .scan:
            ScanScreen(
                visible: visible,
                found: { payload in
                    let country = Locale.current.region?.identifier ?? ""
                    for pairing in payload.computers {
                        let computer = Computer(pairing, known: computers.all, country: country)
                        computers.save(computer, password: pairing.password)
                    }
                    if let hub = payload.hub {
                        computers.saveHub(hub)
                    }
                    place = .list
                },
                typeIn: { place = .edit(nil) },
                back: { place = .list })
        case .edit(let computer):
            EditScreen(
                computer,
                save: { computer, password in
                    computers.save(computer, password: password)
                    place = .list
                },
                remove: { computer in
                    computers.remove(computer)
                    place = .list
                },
                back: { place = .list })
        case .watch(let id, let monitor):
            if visible, let computer = computers.all.first(where: { $0.id == id }) {
                WatchScreen(
                    computer: computer, password: computers.password(of: computer),
                    accepted: { fingerprint in
                        var computer = computer
                        computer.certificate = fingerprint
                        computers.save(computer)
                    },
                    edit: { place = .edit(computer) },
                    close: { place = .list },
                    initialMonitor: monitor)
            }
        case .hubWatch(let target):
            if visible, let client = hubClient {
                let liveTarget = hubTargets.first(where: { $0.id == target.id }) ?? target
                HubWatchScreen(client: client, target: liveTarget, close: { place = .list })
            }
        }
    }
}

private struct ComputerList: View {
    let computers: [Computer]
    let extraHubTargets: [HubTarget]
    let statsByName: [String: HubStats]
    let hubName: String?
    let visible: Bool
    let open: (Computer) -> Void
    let openHub: (HubTarget) -> Void
    let edit: (Computer) -> Void
    let overview: () -> Void
    let scan: () -> Void
    let typeIn: () -> Void
    @State private var answers: [Computer.ID: Bool] = [:]

    private struct Look: Equatable {
        let computers: [Computer]
        let visible: Bool
    }

    private var hasAny: Bool { !computers.isEmpty || !extraHubTargets.isEmpty }

    var body: some View {
        NavigationStack {
            Group {
                if !hasAny { empty } else { list }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color.page.ignoresSafeArea())
            .navigationTitle("Computers")
            .toolbar {
                if hasAny {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button("Overview", action: overview)
                    }
                }
            }
            .safeAreaInset(edge: .bottom) { buttons }
        }
        .task(id: Look(computers: computers, visible: visible)) {
            while visible && !Task.isCancelled {
                await withTaskGroup(of: Void.self) { group in
                    for computer in computers {
                        group.addTask { await look(for: computer) }
                    }
                }
                try? await Task.sleep(for: lookAgain)
            }
        }
    }

    @MainActor private func look(for computer: Computer) async {
        let answered = await reachableHost(of: computer) != nil
        if !Task.isCancelled { answers[computer.id] = answered }
    }

    private var empty: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("No computers yet").font(.title2)
            Text(
                "On a computer with farview, run “farview --\u{2060}pair” with the computer’s name, and scan the code it shows."
            )
            .foregroundStyle(.secondary)
        }
        .padding(20)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var list: some View {
        List {
            ForEach(computers) { computer in
                HStack(spacing: 16) {
                    Button {
                        open(computer)
                    } label: {
                        HStack(spacing: 16) {
                            Monitor(lit: answers[computer.id] == true).frame(width: 56, height: 42)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(computer.name).font(.headline).foregroundStyle(Color.primary)
                                Text(status(of: computer)).font(.subheadline).foregroundStyle(.secondary)
                                if let stats = statsByName[computer.name.lowercased()], !stats.text.isEmpty {
                                    Text(stats.text)
                                        .font(.caption2)
                                        .foregroundStyle(hubStatsColor(stats.severity))
                                        .lineLimit(1)
                                }
                            }
                            Spacer(minLength: 0)
                        }
                        .contentShape(Rectangle())
                    }
                    Button("Edit") { edit(computer) }.foregroundStyle(Color.accent)
                }
                .buttonStyle(.borderless)
                .padding(.vertical, 6)
                .listRowBackground(Color.card)
            }
            ForEach(extraHubTargets) { target in
                Button {
                    openHub(target)
                } label: {
                    HStack(spacing: 16) {
                        Monitor(lit: true).frame(width: 56, height: 42)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(target.name).font(.headline).foregroundStyle(Color.primary)
                            Text(
                                hubName.map { "\(target.protocolName.uppercased()) · via \($0)" }
                                    ?? target.protocolName.uppercased()
                            )
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                            if let stats = target.stats, !stats.text.isEmpty {
                                Text(stats.text)
                                    .font(.caption2)
                                    .foregroundStyle(hubStatsColor(stats.severity))
                                    .lineLimit(1)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.borderless)
                .padding(.vertical, 6)
                .listRowBackground(Color.card)
            }
        }
        .scrollContentBackground(.hidden)
    }

    private func status(of computer: Computer) -> LocalizedStringKey {
        switch answers[computer.id] {
        case nil: "Looking for it…"
        case true?: "Ready"
        case false?: "Not reachable from this network"
        }
    }

    private var buttons: some View {
        HStack(spacing: 12) {
            MainButton(title: "Scan code", wide: true, action: scan)
            Button(action: typeIn) { Text("Type it in").frame(maxWidth: .infinity) }
                .buttonStyle(.bordered)
        }
        .controlSize(.large)
        .padding(.horizontal, 20)
        .padding(.vertical, 12)
        .background(Color.page)
    }
}
