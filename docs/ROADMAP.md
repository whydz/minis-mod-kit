# 迭代欠账（ROADMAP）

本文件记录已知待完善项，供后续迭代使用。**不在对话里重复讨论。**

## P0 · 功能补全

| 项 | 现状 | 目标 | 预估 |
|---|---|---|---|
| 06 HTTPS 解密 | `server.start(ca: nil)`；`BundledCertificateAuthority` 的 `certificateChain`/`identity` 是桩 | 自建 CA：`SecKeyCreateRandomKey` 生成 P-256 密钥 → 手写 DER 编码 X.509 叶证书（带 SAN）→ 组装 `SecIdentity` → 提供 `.mobileconfig` 引导安装到系统信任链 | ~300 行，2 轮构建 |
| 01/04 设置界面 | 只能通过 AI 工具调用 | 「注入与 Hook」页：opainject/ldid/FuckEngine 探测状态、已生成 dylib 列表、最近注入日志、手动注入表单 | ~200 行 |
| 12/13 设置界面 | 二进制在 `ReverseBin/`，只能终端手动用 | 「逆向工具箱」页：工具清单 + 存在性 + 常见命令一键复制 | ~120 行 |
| 08 反检测 | 已从构建移除（无调用点） | 接 `WKUserScript` 注入点后再纳入；否则保持排除 | 需先定位 WebView 初始化锚点 |

## P1 · 工程质量

| 项 | 现状 | 目标 |
|---|---|---|
| `BINARIES` 占位字符串 | `install_reverse_runtime.py` 里有一处占位项 + 二次赋值 | 改为单一定义 + 注释说明依赖关系 |
| `convert()` 命名空间转换 | 正则不分嵌套层级，会误伤 `@State`、`NWProtocolTCP.Options()` | 改用 SwiftPM 模块化（`swift build --package-path`），模块间用 `import` 隔离，取消字符串前缀改名 |
| 锚点漂移检测 | 5 处字符串锚点，上游改动即 `RuntimeError` | 独立 nightly job，只 clone + 断言锚点，不编译 |
| 产物验收 | 人工重测 | CI 步骤自动解包校验：`PlugIns/` 三个 appex、`ReverseBin/` 清单、`__fuckeng_hk` 存在性、符号抽样 |
| 设备端自检自动化 | `build/selftest.sh` 手动跑 | 结果回写 issue 或 artifact |

## P2 · 能力扩展

| 项 | 说明 |
|---|---|
| 签名参数识别 | 06 抓到明文后，按字段名/长度/编码特征标记疑似签名参数 |
| 样本→算法求解 | 同接口多次样本对齐，枚举 MD5/SHA/HMAC + 拼接顺序 + 时间戳/设备号 |
| `symbols.db` | 把 85,347 符号 + 283,533 字符串建成 SQLite，`file_query` 已支持只读 SQL |
| 写前快照/回滚 | `host_file write/rm` 前自动备份到 `/var/minis/.snapshots/`，提供 `host_revert` |
| 二进制 diff | 上游版本比对工具化，替代一次性 `docs/01-diff-report.md` |

## 已定不做的

| 项 | 原因 |
|---|---|
| 02 kfd | 支持范围 `iOS 15.0–16.6.1`；仅能注册 trustcache，TrollStore 已持久化覆盖；自带损坏设备风险提示。二进制已删 |
| 14 品牌 | 换第三方 logo（Az），且牵连三个 appex 的 bundle id 迁移 |
| 10 云备份 | 无代码，等价于 `apk add rclone` |

## 设备约束

- 当前系统 **iOS 16.6.1** —— TrollStore 与 kfd 的最后支持版本，不可升级
- 未启用 `task_for_pid-allow`，故 01/12 对 App Store 签名 App 无效
- 未改 bundle id，新包覆盖安装；回滚包：`OpenMinis-backup-20261208.ipa`
