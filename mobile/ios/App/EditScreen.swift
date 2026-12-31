import SwiftUI

struct EditScreen: View {
    private let computer: Computer?
    private let save: (Computer, _ password: String?) -> Void
    private let remove: (Computer) -> Void
    private let back: () -> Void
    @State private var name: String
    @State private var addresses: String
    @State private var port: String
    @State private var username: String
    @State private var password = ""
    @State private var keyboard: String
    @State private var fpsText: String
    @State private var removing = false

    init(
        _ computer: Computer?, save: @escaping (Computer, _ password: String?) -> Void,
        remove: @escaping (Computer) -> Void, back: @escaping () -> Void
    ) {
        self.computer = computer
        self.save = save
        self.remove = remove
        self.back = back
        let country = Locale.current.region?.identifier ?? ""
        _name = State(initialValue: computer?.name ?? "")
        _addresses = State(initialValue: computer?.hosts.joined(separator: " ") ?? "")
        _port = State(initialValue: String(computer?.port ?? rdpPort))
        _username = State(initialValue: computer?.username ?? "")
        _keyboard = State(initialValue: computer?.keyboard ?? layoutFor(country: country))
        _fpsText = State(initialValue: computer?.fps.map { formatTargetFps($0) } ?? "")
    }

    /// The computer as typed, or nil while something is missing.
    private var edited: Computer? {
        let hosts = hosts(in: addresses)
        let username = username.trimmingCharacters(in: .whitespaces)
        let parsedFps = parseFpsInput(fpsText)
        guard let first = hosts.first, let port = Int(port), (1...65535).contains(port),
            !username.isEmpty, parsedFps.valid, computer != nil || !password.isEmpty
        else { return nil }
        let name = name.trimmingCharacters(in: .whitespaces)
        return Computer(
            id: computer?.id ?? UUID(), name: name.isEmpty ? first : name, hosts: hosts,
            username: username, port: port, keyboard: keyboard, monitors: computer?.monitors ?? 1,
            certificate: computer?.certificate, fps: parsedFps.value)
    }

    /// Empties the password first. Otherwise the system offers to save it, and would then copy it to
    /// the person's other devices.
    private func leave(_ action: @escaping () -> Void) {
        password = ""
        DispatchQueue.main.async(execute: action)
    }

    var body: some View {
        NavigationStack {
            Form {
                Group {
                    Section {
                        LabeledContent("Name") { TextField("Name", text: $name, prompt: Text("Optional")) }
                    }
                    Section {
                        LabeledContent("Addresses") {
                            TextField(
                                "Addresses", text: $addresses, prompt: Text("192.0.2.7"), axis: .vertical
                            )
                            .keyboardType(.URL)
                        }
                        LabeledContent("Port") {
                            TextField("Port", text: $port, prompt: Text(verbatim: "\(rdpPort)")).keyboardType(
                                .numberPad)
                        }
                    } footer: {
                        Text(
                            "Several addresses are fine, such as the local one and the Tailscale one. Separate them with spaces."
                        )
                        .multilineTextAlignment(.leading)
                    }
                    Section {
                        LabeledContent("User name") {
                            TextField("User name", text: $username, prompt: Text("Required"))
                        }
                        LabeledContent("Password") {
                            SecureField(
                                "Password", text: $password,
                                prompt: Text(computer == nil ? "Required" : "Unchanged"))
                        }
                    }
                    Section {
                        Picker("Keyboard layout", selection: $keyboard) {
                            ForEach(layouts, id: \.code) { Text(verbatim: $0.name).tag($0.code) }
                        }
                    } footer: {
                        Text("The layout set on the computer.")
                    }
                    Section {
                        LabeledContent("Target FPS") {
                            TextField("Target FPS", text: $fpsText, prompt: Text("Auto"))
                                .keyboardType(.decimalPad)
                        }
                    } footer: {
                        Text("Leave empty for Auto, or enter 0.1 to 60.")
                    }
                    if computer != nil {
                        Section {
                            Button("Remove computer", role: .destructive) { removing = true }
                        }
                    }
                }
                .listRowBackground(Color.card)
            }
            .multilineTextAlignment(.trailing)
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .scrollContentBackground(.hidden)
            .background(Color.page.ignoresSafeArea())
            .navigationTitle(computer == nil ? "New computer" : "Edit computer")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { leave(back) } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        guard let edited else { return }
                        let password = password.isEmpty ? nil : password
                        leave { save(edited, password) }
                    }
                    .disabled(edited == nil)
                }
            }
        }
        .alert("Remove \(computer?.name ?? "")?", isPresented: $removing) {
            Button("Remove", role: .destructive) { if let computer { remove(computer) } }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Its address and password are deleted from this device.")
        }
    }
}
