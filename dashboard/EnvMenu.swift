import Cocoa
import Foundation

final class EnvMenu: NSObject {
    private let statusItem: NSStatusItem
    private let temps = NSMenuItem(title: "温度: --", action: nil, keyEquivalent: "")
    private let humis = NSMenuItem(title: "湿度: --", action: nil, keyEquivalent: "")
    private let press = NSMenuItem(title: "气压: --", action: nil, keyEquivalent: "")
    private let elevs = NSMenuItem(title: "海拔: --", action: nil, keyEquivalent: "")
    private let radar = NSMenuItem(title: "雷达: --", action: nil, keyEquivalent: "")
    private let stamp = NSMenuItem(title: "更新时间: --", action: nil, keyEquivalent: "")
    private let baseURLString: String
    private let dashboardURL: URL
    private let latestURL: URL
    private var timer: Timer?

    override init() {
        let rawBase = ProcessInfo.processInfo.environment["ENV_DASHBOARD_URL"] ?? "http://127.0.0.1:8765"
        let trimmed = rawBase.hasSuffix("/") ? String(rawBase.dropLast()) : rawBase
        baseURLString = trimmed
        dashboardURL = URL(string: trimmed) ?? URL(string: "http://127.0.0.1:8765")!
        latestURL = URL(string: trimmed + "/api/latest") ?? URL(string: "http://127.0.0.1:8765/api/latest")!
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        super.init()
        if let button = statusItem.button {
            button.font = NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .medium)
            button.title = "Env: …"
        }
        buildMenu()
        requestUpdate()
        let t = Timer(timeInterval: 5.0, target: self, selector: #selector(timerFired),
                      userInfo: nil, repeats: true)
        t.tolerance = 0.5
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    private func buildMenu() {
        let menu = NSMenu()
        menu.addItem(temps)
        menu.addItem(humis)
        menu.addItem(press)
        menu.addItem(elevs)
        menu.addItem(radar)
        menu.addItem(.separator())
        menu.addItem(stamp)
        menu.addItem(.separator())

        let open = NSMenuItem(title: "打开 Web 看板", action: #selector(openDashboard), keyEquivalent: "o")
        open.target = self
        menu.addItem(open)

        let copy = NSMenuItem(title: "复制局域网地址", action: #selector(copyLAN), keyEquivalent: "c")
        copy.target = self
        menu.addItem(copy)

        menu.addItem(.separator())
        let quit = NSMenuItem(title: "退出", action: #selector(quitApp), keyEquivalent: "q")
        quit.target = self
        menu.addItem(quit)

        statusItem.menu = menu
    }

    @objc private func timerFired() { requestUpdate() }

    private func requestUpdate() {
        var req = URLRequest(url: latestURL)
        req.timeoutInterval = 3.0
        req.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: req) { [weak self] data, _, err in
            guard let self = self else { return }
            DispatchQueue.main.async {
                guard err == nil, let data = data,
                      let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
                else {
                    self.setOffline(reason: "服务未启动")
                    return
                }
                self.apply(obj)
            }
        }.resume()
    }

    private func num(_ obj: [String: Any], _ k: String) -> Double? {
        if let d = obj[k] as? Double { return d }
        if let n = obj[k] as? NSNumber { return n.doubleValue }
        return nil
    }

    private func apply(_ obj: [String: Any]) {
        let online = (obj["online"] as? Bool) ?? false
        let temp = num(obj, "temp")
        let humi = num(obj, "humi")
        let pres = num(obj, "pres")

        if !online || temp == nil {
            setOffline(reason: "离线")
            if let age = num(obj, "age") {
                stamp.title = "离线 \(Int(round(age))) 秒 · 最后值"
            }
            // Keep the last known numbers visible, marked as stale.
            if let t = temp {
                temps.title = String(format: "温度: %.1f °C  (离线)", t)
            }
            if let h = humi { humis.title = String(format: "湿度: %.1f %%RH", h) }
            if let p = pres { press.title = String(format: "气压: %.1f hPa", p) }
            if let alt = num(obj, "altitude_m") {
                elevs.title = String(format: "估算海拔: %.0f m", alt)
            }
            if num(obj, "age") == nil { stamp.title = "更新时间: 尚无数据" }
            return
        }

        let t = temp ?? 0, h = humi ?? 0, p = pres ?? 0
        let presence = obj["presence"] as? Bool
        let distCm = num(obj, "distance_cm")
        var barSuffix = ""
        if let present = presence {
            if present {
                if let d = distCm {
                    radar.title = String(format: "雷达: 在席 · %.0f cm", d)
                } else {
                    radar.title = "雷达: 在席"
                }
                barSuffix = " · ●"
            } else {
                radar.title = "雷达: 无人"
                barSuffix = " · ○"
            }
        } else {
            radar.title = "雷达: --"
        }
        if let button = statusItem.button {
            button.title = String(format: "%.1f°C · %.1f%% · %.0fhPa%@", t, h, p, barSuffix)
        }
        temps.title = String(format: "温度: %.1f °C  (%.1f °F)", t, t * 9 / 5 + 32)
        humis.title = String(format: "湿度: %.1f %%RH", h)
        press.title = String(format: "气压: %.1f hPa", p)
        if let alt = num(obj, "altitude_m") {
            elevs.title = String(format: "估算海拔: %.0f m", alt)
        } else if p > 0 {
            let p0 = num(obj, "sea_level_hpa") ?? 1013.25
            let alt = 44330.0 * (1.0 - pow(p / p0, 0.1903))
            elevs.title = String(format: "估算海拔: %.0f m", alt)
        } else {
            elevs.title = "估算海拔: --"
        }
        if let age = num(obj, "age") {
            stamp.title = "更新: \(Int(round(age))) 秒前" + "  ·  在线"
        } else {
            stamp.title = "状态: 在线"
        }
    }

    private func setOffline(reason: String) {
        if let button = statusItem.button {
            button.title = "Env: 离线"
        }
        temps.title = "温度: --"
        humis.title = "湿度: --"
        press.title = "气压: --"
        elevs.title = "估算海拔: --"
        radar.title = "雷达: --"
        if !reason.isEmpty { stamp.title = "状态: \(reason)" }
    }

    @objc private func openDashboard() {
        NSWorkspace.shared.open(dashboardURL)
    }

    @objc private func copyLAN() {
        DispatchQueue.global(qos: .utility).async {
            var ip = "127.0.0.1"
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/usr/sbin/ipconfig")
            p.arguments = ["getifaddr", "en0"]
            let pipe = Pipe()
            p.standardOutput = pipe
            p.standardError = FileHandle.nullDevice
            try? p.run()
            p.waitUntilExit()
            let out = String(data: pipe.fileHandleForReading.readDataToEndOfFile(),
                             encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            if p.terminationStatus == 0 && !out.isEmpty { ip = out }
            else {
                let p2 = Process()
                p2.executableURL = URL(fileURLWithPath: "/usr/sbin/ipconfig")
                p2.arguments = ["getifaddr", "en1"]
                let pipe2 = Pipe()
                p2.standardOutput = pipe2
                p2.standardError = FileHandle.nullDevice
                try? p2.run(); p2.waitUntilExit()
                let out2 = String(data: pipe2.fileHandleForReading.readDataToEndOfFile(),
                                  encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
                if p2.terminationStatus == 0 && !out2.isEmpty { ip = out2 }
            }
            let url = "http://\(ip):8765"
            DispatchQueue.main.async {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(url, forType: .string)
                self.stamp.title = "已复制: \(url)"
            }
        }
    }

    @objc private func quitApp() {
        NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let menu = EnvMenu()
_ = menu
app.run()
