/// The keyboard layouts the library knows, in its order.
let layouts: [(code: String, name: String)] = [
    ("us", "English (US)"),
    ("us-intl", "English (US, international)"),
    ("gb", "English (UK)"),
    ("br", "Portuguese (Brazil)"),
    ("pt", "Portuguese (Portugal)"),
    ("es", "Spanish"),
    ("latam", "Spanish (Latin America)"),
    ("fr", "French"),
    ("be", "Belgian"),
    ("ch-de", "Swiss German"),
    ("ch-fr", "Swiss French"),
    ("de", "German"),
    ("it", "Italian"),
    ("dk", "Danish"),
    ("no", "Norwegian"),
    ("se", "Swedish"),
    ("fi", "Finnish"),
    ("pl", "Polish"),
    ("cz", "Czech"),
    ("tr", "Turkish"),
]

let defaultLayout = "us"

func hasLayout(_ code: String) -> Bool { layouts.contains { $0.code == code } }

func layoutFor(country: String) -> String {
    hasLayout(country.lowercased()) ? country.lowercased() : defaultLayout
}
