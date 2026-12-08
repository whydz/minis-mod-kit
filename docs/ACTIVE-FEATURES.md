# 构建范围（ACTIVE-FEATURES）

本文件是**构建的单一真源**。`features/` 目录保留上游全部 17 个功能以便随时取用，
但只有下面列出的会进入 IPA。与 `FEATURES.md`（上游清单）冲突时，以本文件为准。

## 已启用

| 编号 | 功能 | 进构建方式 | 依赖 |
|---|---|---|---|
| 01 | 动态注入器 | `build/ModKitReverseTools.swift` → `dylib_inject` | `opainject` |
| 04 | Hook 编译器 | 同上 → `hook_compile` | `ldid`、`FuckEngine.dylib`（构建期编译）|
| 06 | 抓包代理 | `features/06-mitm-proxy/src/*.swift` 逐字拷贝 | 无 |
| 08 | 反检测脚本 | `features/08-stealth-js/src/StealthJS.swift` 逐字拷贝 | 无 |
| 12 | 脱壳器 | `shared/bin/decrypt_helper.dylib`、`AVCodec.dylib` | 需 01 注入 |
| 13 | 自签/注入工具包 | `shared/bin/ct_bypass`、`insert_dylib`、`optool`、`install_name_tool`、`trollstorehelper` | 无 |

上游原生已含、无需改动：`03` 宿主访问、`05` 逆向工具链、`07` 人设注入、
`09` 中转站额度、`11` 实时活动、`15` GitHub 连接、`16` 终端、`17` 上下文窗口。

## 明确排除

| 编号 | 功能 | 排除原因 |
|---|---|---|
| 02 | kfd 免越狱信任缓存 | 目的与 TrollStore 重复（TrollStore 已持永久 trustcache）。kfd 唯一增量是内核 r/w，能用于注入 App Store 签名进程，但硬门槛 `iOS 15.0–16.6.1`，且内核漏洞有 panic/数据损坏风险，收益为负。二进制已从 `shared/bin/` 删除。 |
| 10 | 云备份（rclone） | 上游 `build-latest.yml` 的 `Dep 5/5 rclone` 已在编 rclone framework，本功能只补 UI，收益低。 |
| 14 | 品牌与图标 | 按需求排除。注意：`14` 里的「改 bundle id」是版本共存手段，排除后新包会覆盖现有包，出包前需自行备份。 |
| 09 / 11 | 中转站额度 / 实时活动 | 上游原生功能，非本仓库增量。 |

## 关键约束

### 06 / 08 不能走 MMK 前缀改名

`build/integrate_latest.py` 的 `convert()` 会用正则把所有模块的顶层声明改名成 `MMK*`：

```python
names.update(re.findall(r'\b(?:struct|class|enum|protocol)\s+(\w+)', s))
```

`re.findall` **不区分嵌套层级**，所以 `06-mitm-proxy` 里的这些嵌套声明也会被抓进 `names`：

- `MITMProxyServer` → `public enum State`
- `MITMProxyServer` → `public struct Options`
- `HTTPMessageParser` → `public struct Request`
- `ProxyRule` → `public enum Action`

随后全文件替换会误伤：

| 原文 | 被改成 | 结果 |
|---|---|---|
| `@State private var items` | `@MMKState private var items` | SwiftUI 属性包装器失效 |
| `NWProtocolTCP.Options()` | `NWProtocolTCP.MMKOptions()` | 系统类型被改名 |

因此 06 / 08 由 `build/install_reverse_runtime.py` 的 `copy_verbatim()` **逐字拷贝、不加前缀**。
两者本身无跨模块类型引用，独立编译安全。

### 资源落点不写死

`src/ios/iSH/` 是 `PBXFileSystemSynchronizedRootGroup`，Xcode 自行决定资源落盘路径。
运行时统一走 `ModKitBundleLocator.locate(_:)`：先试常见路径，再递归遍历包内兜底。

`install_reverse_runtime.py` 会把二进制同时暂存到两处：

- `src/ios/iSH/Terminal/ModKit/ReverseBin/`
- `src/ios/default_mount/ReverseBin/`（该目录存在时）

### 补丁全部锚点化且可降级

`install_reverse_runtime.py` 的 `patch()` 支持候选锚点列表。查找类补丁
（locator 接入、chmod 兜底）标记为 `required=False`：锚点没命中时**降级但可编译**，
不会让 6.5 小时的 CI 因为一个空行差异整体失败。分发类补丁（工具定义、case 列表）
仍是 `required=True`，缺失即报错。

## 出包流程

```bash
# 1. 主力构建（macOS runner，约 300 分钟）
Actions → build-latest → Run workflow
#    upstream_ref 默认 1a71df0f381cefde80bf912b723de6f9831bc177

# 2. 签名打包（ubuntu runner，约 10 分钟）
Actions → Export Persona manager IPA → Run workflow
#    run_id 填第 1 步的 run 编号

# 3. 取包
Releases → persona-manager → OpenMinis-persona-complete-TrollStore.ipa
```

第 1 步内部会依次执行：

```
integrate_latest.py        6 个模块 → MMK 前缀 → ModKitIntegration 补丁
  └─ install_reverse_runtime.py   01/04 运行时 + 06/08 逐字拷贝 + 二进制暂存 + 模板编译
xcodebuild                 Release / iphoneos / 不签名
```

## 设备端验证

```sh
sh build/selftest.sh
```

检查项对应上表；`FAIL` 项即为该功能未生效。
