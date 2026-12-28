// The flncli menu bar icon. It only reads menu.json: no network, no model.
// Built on this Mac from standard macOS parts, so nothing has to be installed.
import AppKit
import UserNotifications

struct Item: Decodable { let key, title, sub: String; let urgent: Bool }
struct Menu: Decodable { let url: String; let you: [Item]; let working: [Item]; let listening: Bool; let notify: Bool; let quiet: Bool; let trouble: String }

final class App: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    let bar = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let path = CommandLine.arguments[1]
    var known: [String: String]?   // the first read is not news
    var url = "", trouble = ""

    func applicationDidFinishLaunching(_ n: Notification) {
        bar.button?.image = NSImage(systemSymbolName: "arrow.triangle.pull", accessibilityDescription: "flncli")
        bar.button?.imagePosition = .imageLeading
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.requestAuthorization(options: [.alert, .sound]) { _, _ in }
        refresh()
        Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in self?.refresh() }
    }

    func refresh() {
        guard let data = FileManager.default.contents(atPath: path),
              let m = try? JSONDecoder().decode(Menu.self, from: data) else { return }
        url = m.url
        bar.button?.title = m.you.isEmpty ? "" : " \(m.you.count)"
        bar.button?.toolTip = m.you.isEmpty ? "Nothing is waiting for you"
            : "Your turn:\n" + m.you.prefix(5).map { "\($0.title) · \($0.sub)" }.joined(separator: "\n")
        let menu = NSMenu()
        func head(_ s: String) { menu.addItem(NSMenuItem.sectionHeader(title: s)) }
        func link(_ title: String, _ key: String) {
            let r = NSMenuItem(title: title, action: #selector(open(_:)), keyEquivalent: "")
            r.target = self
            r.representedObject = key
            menu.addItem(r)
        }
        func row(_ i: Item) {
            let r = NSMenuItem(title: "", action: #selector(open(_:)), keyEquivalent: "")
            let line = NSMutableAttributedString(string: i.title, attributes: [.font: NSFont.menuFont(ofSize: 0)])
            line.append(NSAttributedString(string: "   " + i.sub, attributes: [.font: NSFont.menuFont(ofSize: 11), .foregroundColor: NSColor.secondaryLabelColor]))
            r.attributedTitle = line
            r.target = self
            r.representedObject = i.key
            r.image = NSImage(systemSymbolName: i.urgent ? "exclamationmark.circle.fill" : icon(i.title), accessibilityDescription: i.urgent ? "Urgent" : nil)
            menu.addItem(r)
        }
        if !m.trouble.isEmpty { menu.addItem(NSMenuItem(title: "⚠ " + m.trouble, action: nil, keyEquivalent: "")) }
        head("Your turn (\(m.you.count))")
        m.you.prefix(7).forEach(row)
        if m.you.count > 7 { link("\(m.you.count - 7) more…", "") }
        if !m.working.isEmpty { head("Assistant is working (\(m.working.count))") }
        menu.addItem(.separator())
        link("Open the page", "")
        link("Practice", "practice")
        if !m.listening { menu.addItem(NSMenuItem(title: "Assistant is off: run flncli", action: nil, keyEquivalent: "")) }
        menu.addItem(NSMenuItem(title: "Hide this icon", action: #selector(NSApplication.terminate(_:)), keyEquivalent: ""))
        bar.menu = menu
        if !m.trouble.isEmpty && trouble.isEmpty && m.notify && !m.quiet { send("flncli cannot read everything", m.trouble, "settings", loud: false) }
        if !m.quiet || m.trouble.isEmpty { trouble = m.trouble }  // trouble at night is told in the morning
        if !m.quiet { notify(m.you, on: m.notify) }  // what comes at night is told once in the morning
    }

    func icon(_ what: String) -> String {
        if what.hasPrefix("Merge") { return "arrow.triangle.merge" }
        if what.hasPrefix("Review") { return "eye" }
        if what.hasPrefix("Test") { return "play.circle" }
        if what.hasPrefix("Fix") { return "wrench" }
        return what.hasPrefix("Answer") ? "bubble.left" : "circle"
    }

    func notify(_ you: [Item], on: Bool) {
        let now = Dictionary(you.map { ($0.key, $0.title) }, uniquingKeysWith: { a, _ in a })
        defer { known = now }
        guard on, let old = known else { return }
        let new = you.filter { old[$0.key] == nil }
        if new.count > 3 { send("\(new.count) new things need you", new.map(\.title).joined(separator: ", "), "", loud: new.contains(where: \.urgent)) }
        else { new.forEach { send($0.title, $0.sub, $0.key, loud: $0.urgent) } }
    }

    func send(_ title: String, _ body: String, _ key: String, loud: Bool) {
        let c = UNMutableNotificationContent()
        c.title = title
        c.body = body
        c.sound = loud ? .default : nil
        c.userInfo = ["key": key]
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "flncli-\(key)", content: c, trigger: nil))
    }

    @objc func open(_ r: NSMenuItem) { show(r.representedObject as? String ?? "") }

    func show(_ key: String) {
        let k = key.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? ""
        if url.hasPrefix("http://127.0.0.1:"), let u = URL(string: url + (k.isEmpty ? "" : "#" + k)) { NSWorkspace.shared.open(u) }
    }

    func userNotificationCenter(_ c: UNUserNotificationCenter, didReceive r: UNNotificationResponse, withCompletionHandler done: @escaping () -> Void) {
        show(r.notification.request.content.userInfo["key"] as? String ?? "")
        done()
    }

    func userNotificationCenter(_ c: UNUserNotificationCenter, willPresent n: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) { done([.banner, .sound]) }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
