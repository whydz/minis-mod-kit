#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install_reverse_runtime.py — 在 integrate_latest.py 之后运行。

补齐 01-dynamic-injector / 04-hook-compiler 运行时，并按「逐字拷贝」通道编入 06 / 08。

  1. build/ModKitReverseTools.swift  → src/ios/iSH/Terminal/ModKit/
  2. ModKitIntegration.swift         → 加 hook_compile / dylib_inject 工具定义与分发，
                                       并加 06 抓包的设置入口
  3. AIChatViewModel+ConcurrentTools.swift → 分发 case 列表补两个工具名
  4. features/06-mitm-proxy/src/*.swift、features/08-stealth-js/src/*.swift → 逐字拷入

为什么 06 / 08 不能走 integrate_latest.py 的 MMK 前缀改名：
  06-mitm-proxy 里有嵌套声明 Action / Request / Options / State，integrate_latest.py 的
  re.findall 会连嵌套的一起抓进 names，随后全文件替换会命中
      @State                          → @MMKState
      NWProtocolTCP.Options()         → NWProtocolTCP.MMKOptions()
  这两个都会直接编译失败。06 / 08 本身自包含（无跨模块类型引用），逐字拷贝即可。

用法: python3 build/install_reverse_runtime.py --upstream <OpenMinis 源码根> --repo <kit 根>
"""

import argparse
import pathlib
import re
import sys

IOK = '\033[32m[ok]\033[0m'
IWARN = '\033[33m[warn]\033[0m'


def log(msg):
    print('[*] ' + msg, flush=True)


def fail(msg):
    print('[x] ' + msg, flush=True)
    raise SystemExit(2)


def patch(path: pathlib.Path, old: str, new: str, *, label: str, required: bool = True):
    """锚点唯一替换。已经改过就跳过；锚点数不为 1 且 required 则报错。"""
    if not path.exists():
        if required:
            fail('缺文件 %s' % path)
        log('%s 跳过：文件不存在 %s' % (IWARN, path))
        return False
    text = path.read_text(encoding='utf-8')
    if new in text:
        log('%s 已存在，跳过：%s' % (label, path.name))
        return False
    count = text.count(old)
    if count != 1:
        if required:
            fail('%s 锚点不唯一（命中 %d 次），%s 需要人工确认' % (label, count, path.name))
        log('%s 锚点命中 %d 次，跳过' % (IWARN, count))
        return False
    path.write_text(text.replace(old, new), encoding='utf-8')
    log('%s 已打补丁：%s' % (label, path.name))
    return True


# ---------------------------------------------------------------- 1. 拷运行时

def copy_runtime(kit: pathlib.Path, dest: pathlib.Path):
    src = kit / 'build' / 'ModKitReverseTools.swift'
    if not src.exists():
        fail('缺 %s' % src)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / 'ModKitReverseTools.swift').write_text(src.read_text(encoding='utf-8'), encoding='utf-8')
    log('已拷入 ModKitReverseTools.swift')


# ------------------------------------------------------- 2. 逐字拷入 06 / 08

VERBATIM = [
    ('06-mitm-proxy', 'src'),
    ('08-stealth-js', 'src'),
]


def copy_verbatim(kit: pathlib.Path, dest: pathlib.Path):
    total = 0
    for module, sub in VERBATIM:
        root = kit / 'features' / module / sub
        if not root.exists():
            log('%s 缺目录 %s，跳过' % (IWARN, root))
            continue
        for i, swift in enumerate(sorted(root.rglob('*.swift'))):
            target = dest / ('v%02d_%s_%s' % (i, module.split('-')[0], swift.name))
            target.write_text(swift.read_text(encoding='utf-8'), encoding='utf-8')
            total += 1
            log('逐字拷入 %s → %s' % (swift.name, target.name))
    log('06/08 共拷入 %d 个文件（未加 MMK 前缀）' % total)
    return total


# ------------------------------------------------ 3. ModKitIntegration 补丁

TOOL_DEFS = '''        result.append(AgentToolDefinition(name:"hook_compile",description:"把 hook 配置写进模板 dylib 的 __DATA,__fuckeng_hk 并签名。hooks 是 JSON 数组，每项含 className / methodName / isClassMethod / hookType。hookType: logMethod | returnConstant | blockMethod | modifyProperty | flexOverride | methodSwizzle。",parameters:["tool_title":title,"hooks":string("JSON array of hook objects"),"name":string("Output dylib name, default HookPayload")],required:["tool_title","hooks"]))
        result.append(AgentToolDefinition(name:"dylib_inject",description:"把 dylib 注入已运行的目标 App。先确认目标 App 正在运行。mode 默认 clean。",parameters:["tool_title":title,"dylib_path":string("Absolute path to the .dylib"),"bundle_id":string("Target app bundle identifier"),"mode":string("clean | standard")],required:["tool_title","dylib_path","bundle_id"]))
'''


def patch_integration(dest: pathlib.Path):
    f = dest / 'ModKitIntegration.swift'
    if not f.exists():
        fail('缺 %s（integrate_latest.py 应先运行）' % f)

    # 3a. 工具定义
    patch(f,
          '        return result\n    }\n}',
          TOOL_DEFS + '        return result\n    }\n}',
          label='[3a] hook_compile/dylib_inject 工具定义')

    # 3b. 分发
    dispatch = '''        if name == "hook_compile" {
            let hooks = (args["hooks"] as? String) ?? ""
            let outputName = (args["name"] as? String) ?? "HookPayload"
            let built = try ModKitHookCompiler.build(hooksJSON: hooks, name: outputName)
            return """
            产物路径：\\(built.path)
            共 \\(built.count) 条 hook，签名：\\(built.signed ? "ldid 已签" : "未签（交给 TrollStore）")

            下一步可直接调用 dylib_inject：
              dylib_path = \\(built.path)
            """
        }
        if name == "dylib_inject" {
            let dylib = try need("dylib_path")
            let bundleID = try need("bundle_id")
            let mode = (args["mode"] as? String) ?? "clean"
            return try ModKitInjector.inject(dylibPath: dylib, bundleID: bundleID, mode: mode)
        }
'''
    patch(f, '        if name == "github" {', dispatch + '        if name == "github" {',
          label='[3b] hook_compile/dylib_inject 分发')

    # 3c. 06 抓包设置入口
    patch(f,
          '            NavigationLink("思维注入") { ModKitPersonaView() }',
          '            NavigationLink("思维注入") { ModKitPersonaView() }\n'
          '            NavigationLink("抓包代理") { ProxySettingsView() }',
          label='[3c] 抓包代理设置入口', required=False)


# ------------------------------------- 4. ConcurrentTools 分发 case 列表

CASE_OLD = ('case "github", "host_access", "host_file", "r2_execute", "binutils_query", "file_query":')
CASE_NEW = ('case "github", "host_access", "host_file", "r2_execute", "binutils_query", "file_query",\n'
            '             "hook_compile", "dylib_inject":')


def patch_dispatch_list(ios: pathlib.Path):
    f = ios / 'Agent' / 'Chat' / 'AIChatViewModel+ConcurrentTools.swift'
    patch(f, CASE_OLD, CASE_NEW, label='[4] 分发 case 列表')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--upstream', required=True)
    ap.add_argument('--repo', required=True)
    args = ap.parse_args()

    upstream = pathlib.Path(args.upstream)
    kit = pathlib.Path(args.repo)
    ios = upstream / 'src' / 'ios'
    dest = ios / 'iSH' / 'Terminal' / 'ModKit'

    if not ios.exists():
        fail('找不到上游 src/ios：%s' % ios)

    copy_runtime(kit, dest)
    copy_verbatim(kit, dest)
    patch_integration(dest)
    patch_dispatch_list(ios)

    count = len(list(dest.glob('*.swift')))
    log('ModKit 目录现有 %d 个 Swift 文件' % count)
    print()
    log('完成。01/04 工具：hook_compile / dylib_inject；06/08 已逐字编入（未改名）。')


if __name__ == '__main__':
    main()
