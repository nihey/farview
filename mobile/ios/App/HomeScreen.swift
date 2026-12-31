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
    }

    @ObservedObject var computers: Computers
    let visible: Bool
    @State private var place = Place.list

    var body: some View {
        content
            .alert("This could not be saved.", isPresented: $computers.failed) {
            } message: {
                Text("The device may be out of space.")
            }
    }

    @ViewBuilder private var content: some View {
        switch place {
        case .list:
            ComputerList(
                computers: computers.all, visible: visible,
                open: { place = .watch($0.id, monitor: 1) },
                edit: { place = .edit($0) },
                overview: { place = .overview },
                scan: { place = .scan },
                typeIn: { place = .edit(nil) })
        case .overview:
            if visible {
                OverviewScreen(
                    computers: computers.all,
                    passwordOf: computers.password(of:),
                    open: { computer, monitor in place = .watch(computer.id, monitor: monitor) },
                    back: { place = .list })
            }
        case .scan:
            ScanScreen(
                visible: visible,
                found: { pairings in
                    let country = Locale.current.region?.identifier ?? ""
                    for pairing in pairings {
                        let computer = Computer(pairing, known: computers.all, country: country)
                        computers.save(computer, password: pairing.password)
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
        }
    }
}

private struct ComputerList: View {
    let computers: [Computer]
    let visible: Bool
    let open: (Computer) -> Void
    let edit: (Computer) -> Void
    let overview: () -> Void
    let scan: () -> Void
    let typeIn: () -> Void
    @State private var answers: [Computer.ID: Bool] = [:]

    private struct Look: Equatable {
        let computers: [Computer]
        let visible: Bool
    }

    var body: some View {
        NavigationStack {
            Group {
                if computers.isEmpty { empty } else { list }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color.page.ignoresSafeArea())
            .navigationTitle("Computers")
            .toolbar {
                if !computers.isEmpty {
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
        List(computers) { computer in
            HStack(spacing: 16) {
                Button {
                    open(computer)
                } label: {
                    HStack(spacing: 16) {
                        Monitor(lit: answers[computer.id] == true).frame(width: 56, height: 42)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(computer.name).font(.headline).foregroundStyle(Color.primary)
                            Text(status(of: computer)).font(.subheadline).foregroundStyle(.secondary)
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
