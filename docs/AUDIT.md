# 代码审计（AUDIT）

审到 commit `cf9dcfa` 为止的全部增量代码。方法：符号级比对已装包、逐文件 import/符号闭包分析、
Mach-O 依赖解析、跨语言契约核对（Swift 写入 ↔ ObjC 引擎读取）。

## 一、正确性矩阵

| 模块 | 契约核对 | 依赖核对 | 结论 |
|---|---|---|---|
| 01 `dylib_inject` | `opainject <pid> <dylib> [--trustcache]` 与 `FuckDynamicInjector.m` 源码一致 | opainject 仅依赖系统框架（Foundation/CoreSymbolication/libSystem），无需伴随库 | 正确 |
| 04 `hook_compile` | Swift 编码键 `className/methodName/isClassMethod/hookType/returnValue/property` 与 `FuckEngine.m` 读取键**逐一匹配** | 模板 dylib 由 CI 编译；`ldid` 仅依赖 libc++/libSystem | 正确 |
| 06 抓包 | `NWListener` + `Network`/`Security` import 齐全 | 无外部二进制 | 见「功能限制」 |
| 09 中转站 | `RelaySettingsView` 有 `public init()`，可直接构造 | 无外部二进制 | 正确 |
| 12 脱壳 | dylib 依赖系统框架 | — | 需 01 注入后生效 |
| 13 自签工具 | — | `ct_bypass → libcrypto.3`；`install_name_tool → libiosexec.1 + libxar.1`；`libcrypto/libintl/libxar → libiosexec.1` | 已补三个依赖库 |

## 二、本轮修掉的缺陷（会导致构建失败或功能不可用）

| # | 缺陷 | 后果 | 修法 |
|---|---|---|---|
| 1 | `06/ProxySettingsView.swift` 缺 `import Combine` | `ObservableObject` / `@Published` 未定义 → 编译失败 | `ensure_imports()` 自动补 |
| 2 | `09/RelayQuota.swift` 缺 `import Combine` | 同上 | 自动补 |
| 3 | `09/RelayQuota.swift` 缺 `import Security` | `SecItemAdd` / `kSec*` / `SecCertificateCopyData` 未定义 | 自动补 |
| 4 | `@_silgen_name` 用在 enum 内静态方法上 | 未定义行为，可能拒绝编译 | 改 `dlsym(RTLD_DEFAULT,…)` + `@convention(c)` |
| 5 | 未暂存 `libcrypto.3.dylib` | `ct_bypass` dyld 加载失败 | 加入 BINARIES |
| 6 | 未暂存 `libiosexec.1.dylib` | `install_name_tool` 及上述两个库连带失败 | 加入 BINARIES |
| 7 | 未暂存 `libxar.1.dylib` | `install_name_tool` 加载失败 | 加入 BINARIES |

## 三、死代码

| 项 | 位置 | 处置 |
|---|---|---|
| `StealthJS` 整模块 | `features/08-stealth-js` | **已从构建移除**（未接 `WKUserScript`，零调用点）|
| `BundledCertificateAuthority` | `06/MITMProxyCore.swift:112` | 保留（作者原码），实为桩，见功能限制 |
| `ModKitBundleLocator.describeSearch()` | `build/ModKitBundleLocator.swift` | 保留（诊断用，6 行）|
| `ModKitHookSpec` memberwise init | `build/ModKitReverseTools.swift` | 保留（公开 API，实际只走 `init(from:)`）|
| `blockBody` 字段 | 编码写入但引擎**不读** | 保留以兼容格式；`hookType=blockMethod` 实际是「返回零值」 |
| `hookConfig.version/engine` | 引擎只读 `hooks` 键 | 保留以兼容格式 |
| `FuckInjectRunner`(242K)、`CydiaSubstrate.framework.zip`(205K)、`libintl.8.dylib`(177K)、`cat/chown/cp/mkdir/mv/rm`(784K) | `shared/bin` | 不暂存。实测 `FuckEngine.m` 内 `MSHook` 出现 0 次，Substrate 不需；03 的工具由纯 Swift 实现替代 |
| `BINARIES` 里的占位字符串 + 二次赋值 | `build/install_reverse_runtime.py` | **待清理**（纯美观问题，不影响功能；下一轮构建一并处理，避免为它再排一次队） |

## 四、功能限制（诚实标注）

### 06 抓包：只能明文 HTTP

- `ProxySettingsView.swift:214` → `server.start(options: options, ca: nil)`
- `BundledCertificateAuthority.certificateChain(for:)` → 恒抛 `ProxyError.caMissing`
- `BundledCertificateAuthority.identity(for:)` → 恒返回 `nil`
- `MITMProxyServer.handleConnect` 里 `guard let identity else { 纯隧道 }` → HTTPS 永远走透传

能力边界：

| 能 | 不能 |
|---|---|
| 记录/改写明文 HTTP 请求与响应 | HTTPS 正文 |
| 记录 HTTPS 的 CONNECT 目标域名 | HTTPS header / body |
| 规则匹配（setHeader / block / mock / rewriteBody）用于明文 | 对 HTTPS 应用规则 |

真做 HTTPS MITM 需自建 CA：`SecKeyCreateRandomKey` → 手写 DER 生成 X.509 → 组装 `SecIdentity`
（Security 框架无 X.509 builder），约 300 行，未实现。

### 01 注入：目标范围

| 目标 | 可否注入 | 依据 |
|---|---|---|
| TrollStore 签名的 App（含本 App 自身） | 预期可以 | `get-task-allow` + `platform-application` |
| App Store 签名 App | 不能 | 缺 `task_for_pid-allow`；kfd 已排除 |

## 五、缺失项（未实现，非缺陷）

1. **01 / 04 无设置界面** —— 只能通过 AI 工具调用，无状态可视化、无手动注入入口
2. **12 / 13 无界面** —— 二进制位于 `ReverseBin/`，只能终端手动使用
3. **08 反检测未接入** —— 已移除
4. **10 云备份** —— 用 `apk add rclone`，不参与构建

## 六、设备端验证计划（装完必跑）

```sh
sh /var/minis/workspace/selftest.sh      # 环境层
```

| # | 测试 | 通过判据 |
|---|---|---|
| 1 | 冷启动 3 次 | 不闪退，设置页「扩展功能」可进 |
| 2 | 04 生成 → 校验 → 签名 | `hook_compile` 返回路径；`llvm-objdump --macho -h` 见 `__fuckeng_hk`；`ldid -S` rc=0 |
| 3 | 01 注入自身 | `dylib_inject` 目标 `com.openminis.app`，`opainject rc=0` |
| 4 | 06 明文抓包 | 开代理 → 浏览 `http://neverssl.com` → 抓包列表出现该请求 |
| 5 | 06 HTTPS 域名 | 访问 `https://example.com` → 列表出现 `example.com:443`，无正文（符合预期） |
| 6 | 09 中转站 | 添加账号 → 重启 App → 账号仍在（Keychain 持久化）|
| 7 | 13 工具可执行 | `ct_bypass`、`install_name_tool` 无参数运行不报 dyld 错误 |
| 8 | 12 脱壳 | 对已解密 Mach-O dump 成功（需 01 先通）|
| 9 | 03 宿主访问 | 授权任一目录 → `/var/minis/host` 出现对应挂载点 |

任一项失败，记录 `rc` 与输出原文，据此定位。
