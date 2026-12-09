//
//  ModKitShim.swift
//  build/ — 由 build/install_reverse_runtime.py 拷进 src/ios/iSH/Terminal/ModKit/
//
//  作用：让 features/01 与 features/04 的**作者原封源码**能在 ModKit 同步组里编译，
//  而无需 ObjC Bridging Header，也无需修改 project.pbxproj。
//
//  原封源码的依赖面（已逐行核实）：
//    core/ToolError.swift        → 7 行，纯 Swift
//    core/POSIXRunner.swift      → 151 行，纯 Swift + Darwin（提供 POSIX.run / ShellResult）
//    core/JailbreakRoot.swift    → 19 行，内部仅一处 ObjC 调用 FuckScanJailbreakRoot()
//    features/04 HookKit.swift   → 只用上述三者；FuckEngine 仅作字符串常量
//    features/01 DynamicInjector.swift → 调用 FuckDynamicInjector 的两个类方法 + FuckScanJailbreakRoot
//
//  **签名必须与原 ObjC 版逐字一致**（否则原封源码编译失败）：
//    +[FuckDynamicInjector cliInjectWithDylibPath:bundleID:mode:]
//    +[FuckDynamicInjector injectDylib:intoBundleID:mode:progress:completion:]
//
//  GPL-3.0
//

import Foundation
import Darwin

// MARK: - 越狱根扫描（替代 FuckDynamicInjector.m 的 FuckScanJailbreakRoot）

/// 扫描常见越狱根路径。命中 ldid / opainject / sh 任一即认为有效。
public func FuckScanJailbreakRoot() -> String? {
    let fm = FileManager.default
    let candidates = ["/var/jb", "/", "/private/preboot/jb"]
    for root in candidates {
        for probe in ["usr/bin/ldid", "basebin/opainject", "usr/bin/sh", "bin/sh"] {
            let path = (root as NSString).appendingPathComponent(probe)
            if fm.fileExists(atPath: path) {
                return root
            }
        }
    }
    return nil
}

// MARK: - 注入模式（与 FuckDynamicInjector.h 的 FuckInjectMode 对齐）

public enum FuckInjectMode: Int32 {
    case standard = 0   // task_for_pid + dlopen
    case clean = 1      // opainject + sandbox extension（默认）
}

// MARK: - 注入器（方法签名与 ObjC 版逐字对齐）

public final class FuckDynamicInjector: NSObject {

    /// `+[FuckDynamicInjector cliInjectWithDylibPath:bundleID:mode:]`
    /// 子进程入口（root 自举后由 main() 转发过来）。返回值即进程 exit code。
    @discardableResult
    public static func cliInject(withDylibPath dylibPath: String,
                                 bundleID: String,
                                 mode: FuckInjectMode) -> Int32 {
        cliInjectWithDylibPath(dylibPath, bundleID: bundleID, mode: mode)
    }

    /// Swift 侧的原始名（ObjC selector 的直译），供 01 源码直接调用。
    @discardableResult
    public static func cliInjectWithDylibPath(_ dylibPath: String,
                                              bundleID: String,
                                              mode: FuckInjectMode) -> Int32 {
        guard let opainject = findOpainject() else {
            FileHandle.standardError.write(Data("opainject not found\n".utf8))
            return 1
        }
        guard let pid = findPID(bundleID: bundleID) else {
            FileHandle.standardError.write(Data("target not running: \(bundleID)\n".utf8))
            return 2
        }
        var argv = [opainject, String(pid), dylibPath]
        if mode == .clean { argv.append("--trustcache") }
        let rc = spawn(argv)
        FileHandle.standardError.write(Data("opainject rc=\(rc) pid=\(pid)\n".utf8))
        return rc
    }

    /// `+[FuckDynamicInjector injectDylib:intoBundleID:mode:progress:completion:]`
    /// progress / completion 均切回主线程回调。
    public static func injectDylib(_ dylibPath: String,
                                   intoBundleID bundleID: String,
                                   mode: FuckInjectMode,
                                   progress: ((String) -> Void)?,
                                   completion: ((Bool, String) -> Void)?) {
        DispatchQueue.global(qos: .userInitiated).async {
            func report(_ message: String) {
                guard let progress else { return }
                DispatchQueue.main.async { progress(message) }
            }
            func finish(_ ok: Bool, _ detail: String) {
                guard let completion else { return }
                DispatchQueue.main.async { completion(ok, detail) }
            }

            guard FileManager.default.fileExists(atPath: dylibPath) else {
                finish(false, "dylib 文件不存在：\(dylibPath)")
                return
            }
            guard let opainject = findOpainject() else {
                finish(false, "注入失败：未找到 opainject")
                return
            }
            report("正在查找目标进程…")
            guard let pid = findPID(bundleID: bundleID) else {
                finish(false, "注入失败：目标 App 未运行（\(bundleID)）")
                return
            }
            report("找到进程 \(pid)，开始注入…")
            var argv = [opainject, String(pid), dylibPath]
            if mode == .clean { argv.append("--trustcache") }
            let rc = spawn(argv)
            if rc == 0 {
                finish(true, "opainject rc=0 pid=\(pid)")
            } else {
                finish(false, "注入失败 (opainject rc=\(rc) pid=\(pid))")
            }
        }
    }

    // MARK: - 内部工具

    static func findOpainject() -> String? {
        let fm = FileManager.default
        let bundle = Bundle.main.bundlePath as NSString
        var candidates = [
            bundle.appendingPathComponent("opainject"),
            bundle.appendingPathComponent("ReverseBin/opainject"),
            ModKitBundleLocator.locate("opainject") ?? "",
        ]
        if let root = FuckScanJailbreakRoot() {
            candidates.append((root as NSString).appendingPathComponent("basebin/opainject"))
            candidates.append((root as NSString).appendingPathComponent("usr/bin/opainject"))
        }
        candidates.append("/var/jb/basebin/opainject")
        candidates.append("/var/jb/usr/bin/opainject")
        candidates.append("/usr/bin/opainject")
        return candidates.first { !$0.isEmpty && fm.isExecutableFile(atPath: $0) }
    }

    static func findPID(bundleID: String) -> pid_t? {
        ModKitProcTable.findPIDs(bundleID: bundleID).first
    }

    /// 同步执行，stdout/stderr 合并到临时文件
    static func spawn(_ argv: [String]) -> Int32 {
        guard let executable = argv.first else { return -1 }
        if !FileManager.default.isExecutableFile(atPath: executable) {
            _ = try? FileManager.default.setAttributes(
                [.posixPermissions: 0o755], ofItemAtPath: executable)
        }
        guard FileManager.default.isExecutableFile(atPath: executable) else { return -1 }

        let logPath = NSTemporaryDirectory() + "modkit-inject-\(UUID().uuidString).log"
        FileManager.default.createFile(atPath: logPath, contents: nil)
        guard let handle = FileHandle(forWritingAtPath: logPath) else { return -2 }
        defer { try? handle.close() }
        let fd = handle.fileDescriptor

        var actions: posix_spawn_file_actions_t?
        posix_spawn_file_actions_init(&actions)
        posix_spawn_file_actions_adddup2(&actions, fd, STDOUT_FILENO)
        posix_spawn_file_actions_adddup2(&actions, fd, STDERR_FILENO)

        var cargv: [UnsafeMutablePointer<CChar>?] = argv.map { strdup($0) }
        cargv.append(nil)
        defer { for p in cargv { if let p { free(p) } } }

        var cenvp: [UnsafeMutablePointer<CChar>?] = ProcessInfo.processInfo.environment
            .map { strdup("\($0.key)=\($0.value)") }
        cenvp.append(nil)
        defer { for p in cenvp { if let p { free(p) } } }

        var pid: pid_t = 0
        let rc = posix_spawn(&pid, executable, &actions, nil, &cargv, &cenvp)
        posix_spawn_file_actions_destroy(&actions)
        guard rc == 0 else { return Int32(-rc) }

        var status: Int32 = 0
        let deadline = Date().addingTimeInterval(120)
        while true {
            let waited = waitpid(pid, &status, WNOHANG)
            if waited == pid { break }
            if waited < 0 { break }
            if Date() > deadline {
                kill(pid, SIGKILL)
                _ = waitpid(pid, &status, 0)
                return -3
            }
            usleep(20_000)
        }
        let code: Int32 = (status & 0x7f) == 0 ? (status >> 8) & 0xff : status & 0x7f
        if let out = try? String(contentsOfFile: logPath, encoding: .utf8), !out.isEmpty {
            FileHandle.standardError.write(Data(out.utf8))
        }
        try? FileManager.default.removeItem(atPath: logPath)
        return code
    }
}
