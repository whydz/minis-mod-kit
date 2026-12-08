# 构建范围（ACTIVE-FEATURES）

本文件是**构建的单一真源**。`features/` 目录保留上游全部功能以便随时取用，
但只有下表列出的进入 IPA。与本文件冲突的一律以本文件为准。

## 已启用

| 编号 | 功能 | 进构建方式 | 依赖 |
|---|---|---|---|
| 01 | 动态注入器 | `build/ModKitReverseTools.swift` → `dylib_inject` | `opainject` |
| 04 | Hook 编译器 | 同上 → `hook_compile` | `ldid`、`FuckEngine.dylib`（构建期编译）|
| 06 | 抓包代理 | `features/06-mitm-proxy/src/*.swift` 逐字拷贝 + 设置入口「抓包代理」 | 无 |
| 08 | 反检测脚本 | `features/08-stealth-js/src/StealthJS.swift` 逐字拷贝，注入 `BrowserUseManager.makeWebView` 的 userContentController，设置入口「反检测脚本」 | 无 |
| 09 | 中转站与额度 | `features/09-relay-quota/src/*.swift` 逐字拷贝 + 设置入口「中转站与额度」 | 无 |
| 12 | 脱壳器 | `shared/bin/decrypt_helper.dylib`、`AVCodec.dylib` | 需 01 注入 |
| 13 | 自签/注入工具包 | `shared/bin` 内 9 个二进制 + `libcrypto.3` / `libiosexec.1` / `libxar.1` | 无 |

上游原生、无需改动：`03` 宿主访问、`05` 逆向工具链、`07` 人设注入、`11` 实时活动、
`15` GitHub 连接、`16` 终端、`17` 上下文窗口。

## 明确排除

| 编号 | 功能 | 排除原因 |
|---|---|---|
| 02 | kfd 免越狱信任缓存 | 支持范围 `iOS 15.0–16.6.1`；唯一能力为注册 trustcache，TrollStore 已持久化覆盖；自带 `Previous run may have corrupted device` 风险。二进制已删 |
| 10 | 云备份（rclone） | 无源码，等价于 `apk add rclone`，不参与构建 |
| 14 | 品牌与图标 | 换第三方 logo（Az），且牵连三个 appex 的 bundle id 迁移 |

## 关键约束

### 06 / 08 / 09 不走 MMK 前缀改名

`build/integrate_latest.py` 的 `convert()` 用正则给顶层声明加 `MMK` 前缀。
`re.findall` 不区分嵌套层级，06 里的嵌套 `Action` / `Request` / `Options` / `State`
会被抓进 `names`，随后全文件替换命中：

| 原文 | 被改成 | 结果 |
|---|---|---|
| `@State private var items` | `@MMKState private var items` | SwiftUI 属性包装器失效 |
| `NWProtocolTCP.Options()` | `NWProtocolTCP.MMKOptions()` | 系统类型被改名 |

因此这三个模块由 `install_reverse_runtime.py` 的 `copy_verbatim()` 逐字拷贝、不加前缀。

### 08 的接线点

`src/ios/Agent/BrowserUse/BrowserUseManager.swift` 中
`config.userContentController.addUserScript(printBridgeScript())` 之后追加：

```swift
if StealthJS.isEnabled {
    config.userContentController.addUserScript(
        WKUserScript(source: StealthJS.makeScript(),
                     injectionTime: .atDocumentStart,
                     forMainFrameOnly: false))
}
```

该锚点在全仓库唯一（`desktopViewportScript` 是另一行）。开关与种子存于
`UserDefaults` 的 `reverse.stealth.enabled` / `reverse.stealth.seed`。

### 07 的启用状态文案

`features/07-persona-injection/reconstruction/PersonaViews.swift` 源码里仍是
`"已启用 · 范围待匹配"`；`integrate_latest.py` 拷贝后在 ModKit 目录内替换为
`"已启用：<当前清单名>"`，并新增 `activePersona` 计算属性。

### 资源落点不写死

`src/ios/iSH/` 是 `PBXFileSystemSynchronizedRootGroup`，Xcode 自行决定资源落盘路径。
运行时统一走 `ModKitBundleLocator.locate(_:)`：先试常见路径，再递归遍历包内兜底。
二进制同时暂存到 `iSH/Terminal/ModKit/ReverseBin/` 与 `src/ios/default_mount/ReverseBin/`。

## 出包流程

```
Actions → build-latest → Run workflow
  upstream_ref 默认 1a71df0f381cefde80bf912b723de6f9831bc177
Actions → Export Persona manager IPA → Run workflow
  run_id 填上一步 run 编号
Releases → persona-manager → OpenMinis-persona-complete-TrollStore.ipa
```

## 设备端验证

```sh
sh build/selftest.sh
```

测试项与判据见 `docs/AUDIT.md` 第六节。
