// Список участников чата встречи Teams по названию встречи (через macOS Accessibility).
// Использование: ./teams_meeting_participants "<точное название встречи>"
// Имена выводятся в stdout (по одному в строке), статус и ошибки — в stderr.
// Только чтение: скрипт нажимает строку чата в списке и кнопку участников, ничего не вводит и не отправляет.
import AppKit
import ApplicationServices
import Darwin
setbuf(stdout, nil)

func fail(_ message: String) -> Never {
    fputs("ERROR: \(message)\n", stderr)
    exit(1)
}
func log(_ message: String) { fputs(message + "\n", stderr) }

func attr(_ e: AXUIElement, _ key: String) -> CFTypeRef? {
    var v: CFTypeRef?
    return AXUIElementCopyAttributeValue(e, key as CFString, &v) == .success ? v : nil
}
func string(_ e: AXUIElement, _ key: String) -> String { attr(e, key) as? String ?? "" }
func children(_ e: AXUIElement) -> [AXUIElement] { attr(e, "AXChildren") as? [AXUIElement] ?? [] }
func firstText(_ e: AXUIElement) -> String? {
    if string(e, "AXRole") == "AXStaticText" { return string(e, "AXValue") }
    for c in children(e) { if let v = firstText(c) { return v } }
    return nil
}
func pause(_ seconds: Double) { RunLoop.current.run(until: Date(timeIntervalSinceNow: seconds)) }
func waitFor(_ timeout: Double, _ condition: () -> Bool) -> Bool {
    let deadline = Date(timeIntervalSinceNow: timeout)
    while Date() < deadline {
        if condition() { return true }
        pause(0.25)
    }
    return condition()
}

guard CommandLine.arguments.count == 2, !CommandLine.arguments[1].isEmpty else {
    fail("usage: teams_meeting_participants \"<exact meeting name>\"")
}
let meetingName = CommandLine.arguments[1]

guard let app = NSRunningApplication.runningApplications(withBundleIdentifier: "com.microsoft.teams2").first else {
    fail("Teams is not running")
}
// Teams должен быть активным приложением (иначе события прокрутки уйдут не туда),
// а режим AXEnhancedUserInterface Teams сбрасывает при потере фокуса — включаем заново.
let activator = Process()
activator.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
activator.arguments = [
    "-e", "tell application id \"com.microsoft.teams2\" to activate",
    "-e", "tell application \"System Events\" to tell application process \"MSTeams\" to set frontmost to true",
]
try? activator.run()
activator.waitUntilExit()
guard waitFor(5, { NSWorkspace.shared.frontmostApplication?.processIdentifier == app.processIdentifier }) else {
    fail("Could not bring Teams to the front")
}
let root = AXUIElementCreateApplication(app.processIdentifier)
AXUIElementSetAttributeValue(root, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue)
guard let window = (attr(root, "AXWindows") as? [AXUIElement])?.first else { fail("No Teams window") }

// Собирает все подходящие элементы. Ветки с историей сообщений и профилем не обходятся.
func findAll(skipOutline: Bool, _ match: (AXUIElement, String, String) -> Bool) -> [AXUIElement] {
    var found: [AXUIElement] = []
    var visited = 0
    func walk(_ e: AXUIElement, _ depth: Int) {
        visited += 1
        if visited > 6000 || depth > 55 { return }
        let role = string(e, "AXRole")
        let title = string(e, "AXTitle")
        if title == "Message List" || title == "Apps" || title == "Profile Card" { return }
        if skipOutline && role == "AXOutline" { return }
        if match(e, role, title) { found.append(e) }
        for c in children(e) { walk(c, depth + 1) }
    }
    walk(window, 0)
    return found
}
func press(_ e: AXUIElement) {
    guard AXUIElementPerformAction(e, "AXPress" as CFString) == .success else { fail("AXPress failed") }
}

// Если от прошлого запуска осталась открытая панель участников, она скрывает список чатов: закрываем её.
func participantsGridOpen() -> Bool {
    !findAll(skipOutline: true, { _, role, title in role == "AXGroup" && title == "grid" }).isEmpty
}
if waitFor(3, { participantsGridOpen() }) {
    log("Participants panel is open from a previous run; closing it")
    for _ in 0..<3 where participantsGridOpen() {
        let esc = Process()
        esc.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        esc.arguments = ["-e", "tell application \"System Events\" to key code 53"]
        try? esc.run()
        esc.waitUntilExit()
        _ = waitFor(2, { !participantsGridOpen() })
    }
    guard !participantsGridOpen() else { fail("Could not close the participants panel; close it manually") }
}

// Ждём, пока Teams раскроет веб-дерево (после включения режима оно появляется не сразу).
guard waitFor(15, { !findAll(skipOutline: false, { _, role, _ in role == "AXRow" }).isEmpty }) else {
    fail("Teams UI tree is empty: check Accessibility permission for the host app and that the chat list is visible")
}

if meetingName == "--list" {
    let all = findAll(skipOutline: false) { _, role, title in role == "AXRow" && title.hasPrefix("Meeting chat ") }
    for r in all { print(firstText(r) ?? string(r, "AXTitle")) }
    log("Loaded meeting chats: \(all.count)")
    exit(0)
}

// 1. Строка чата встречи в списке слева: точное совпадение названия, без частичных.
let rows = findAll(skipOutline: false) { e, role, title in
    role == "AXRow" && title.hasPrefix("Meeting chat ") && firstText(e) == meetingName
}
if rows.isEmpty { fail("Meeting chat \"\(meetingName)\" not found among loaded chats (try 'See more' / search in Teams)") }
if rows.count > 1 { fail("\(rows.count) chats are named \"\(meetingName)\"; open the right one manually and use the 'current chat' mode") }
press(rows[0])
log("Opened chat: \(meetingName)")

// 2. Кнопка участников, из подписи берём ожидаемое число.
func participantsButton() -> AXUIElement? {
    findAll(skipOutline: true) { _, role, title in
        role == "AXPopUpButton" && title.hasPrefix("View and add participants,")
    }.first
}
guard waitFor(8, { string(window, "AXTitle").contains(meetingName) && participantsButton() != nil }) else {
    fail("Chat did not open or participants button not found")
}
let buttonTitle = string(participantsButton()!, "AXTitle")
guard let range = buttonTitle.range(of: "\\d+(?= participants)", options: .regularExpression),
      let expected = Int(buttonTitle[range]) else { fail("Cannot read participant count from: \(buttonTitle)") }
log("Expected participants: \(expected)")
press(participantsButton()!)

// 3. Список виртуализирован: читаем видимый фрагмент, прокручиваем, повторяем до полного набора.
func grid() -> AXUIElement? { findAll(skipOutline: true) { _, role, title in role == "AXGroup" && title == "grid" }.first }
guard waitFor(8, { grid() != nil }) else { fail("Participants list did not open") }
pause(0.6)

var seen = Set<String>()
var ordered: [String] = []
var previous: [String] = []
var stuck = 0
for page in 0..<(expected / 5 + 10) {
    guard NSWorkspace.shared.frontmostApplication?.processIdentifier == app.processIdentifier else {
        fail("Teams lost focus; scrolling cancelled (\(ordered.count) of \(expected) collected)")
    }
    guard string(window, "AXTitle").contains(meetingName) else { fail("Chat changed during reading") }
    guard let g = grid() else { fail("Participants list disappeared") }
    var names: [String] = []
    func read(_ e: AXUIElement) {
        if string(e, "AXRole") == "AXMenuItem" {
            if let n = firstText(e), !n.isEmpty { names.append(n) }
            return
        }
        for c in children(e) { read(c) }
    }
    read(g)
    for n in names where seen.insert(n).inserted { ordered.append(n) }
    log("page \(page + 1): visible \(names.count), collected \(ordered.count)/\(expected)")
    if ordered.count >= expected { break }
    stuck = names == previous ? stuck + 1 : 0
    guard stuck < 3 else { fail("List stopped changing: \(ordered.count) of \(expected) collected") }
    previous = names

    guard let pos = attr(g, "AXPosition"), let size = attr(g, "AXSize") else { fail("List bounds unavailable") }
    var origin = CGPoint.zero
    var extent = CGSize.zero
    AXValueGetValue(pos as! AXValue, .cgPoint, &origin)
    AXValueGetValue(size as! AXValue, .cgSize, &extent)
    let point = CGPoint(x: origin.x + extent.width / 2, y: origin.y + extent.height / 2)
    var hit: AXUIElement?
    guard AXUIElementCopyElementAtPosition(root, Float(point.x), Float(point.y), &hit) == .success,
          var ancestor = hit else { fail("Cannot verify scroll target") }
    var inside = false
    for _ in 0..<20 {
        if CFEqual(ancestor, g) { inside = true; break }
        guard let parent = attr(ancestor, "AXParent") else { break }
        ancestor = parent as! AXUIElement
    }
    guard inside else { fail("Pointer is not over the participants list; scrolling cancelled") }
    CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)?
        .post(tap: .cghidEventTap)
    let scroll = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1, wheel1: -150, wheel2: 0, wheel3: 0)
    scroll?.location = point
    scroll?.post(tap: .cghidEventTap)
    pause(0.4)
}
guard ordered.count == expected else { fail("Incomplete: \(ordered.count) of \(expected)") }
for n in ordered { print(n) }
log("OK: \(ordered.count) of \(expected)")
