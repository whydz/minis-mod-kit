//
//  ModKitBundleLocator.swift
//  build/ — 由 build/install_reverse_runtime.py 拷进 src/ios/iSH/Terminal/ModKit/
//
//  Xcode 16 的 PBXFileSystemSynchronizedRootGroup 会自己决定资源落盘路径，
//  不同版本 / 不同 Xcode 可能给出 Terminal/ModKit/ReverseBin 或直接 ReverseBin。
//  这里用「先试常见位置、再递归兜底」的方式定位，不依赖任何路径假设。
//
//  GPL-3.0
//

import Foundation

public enum ModKitBundleLocator {

    private static var cache: [String: String] = [:]
    private static let lock = NSLock()

    /// 在 App 包内按文件名定位资源，返回绝对路径
    public static func locate(_ name: String) -> String? {
        lock.lock()
        if let hit = cache[name] { lock.unlock(); return hit }
        lock.unlock()

        let root = Bundle.main.bundlePath
        let fm = FileManager.default

        // 1. 常见位置，避免每次全包遍历
        let quick = [
            "\(root)/\(name)",
            "\(root)/ReverseBin/\(name)",
            "\(root)/Terminal/ModKit/ReverseBin/\(name)",
            "\(root)/Terminal/ReverseBin/\(name)",
            "\(root)/default_mount/ReverseBin/\(name)",
            "\(root)/default_mount/\(name)",
        ]

        var found: String?
        for path in quick where fm.fileExists(atPath: path) {
            found = path
            break
        }

        // 2. 递归兜底
        if found == nil, let walker = fm.enumerator(atPath: root) {
            for case let rel as String in walker {
                guard (rel as NSString).lastPathComponent == name else { continue }
                let abs = root + "/" + rel
                if fm.fileExists(atPath: abs) { found = abs; break }
            }
        }

        if let found {
            lock.lock(); cache[name] = found; lock.unlock()
        }
        return found
    }

    /// 列出包内 ReverseBin 目录（诊断用）
    public static func describeSearch() -> String {
        let names = ["opainject", "ldid", "FuckEngine.dylib"]
        return names
            .map { "\($0): \(locate($0) ?? "未找到")" }
            .joined(separator: "\n")
    }
}
