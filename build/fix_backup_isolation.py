#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fix_backup_isolation.py — 备份页主 actor 隔离修补。

`BackupDestinations` 标注 `@MainActor`，所以 `listPackages(folderId:)` 也是
主 actor 隔离。两个备份页把它包进 `Task.detached` 再取 `.value`：闭包体
本身不继承隔离，调用因此变成 async 表达式却没有 `await`，Xcode 16 报

    error: expression is 'async' but is not marked with 'await'

包一层 detached 也不省时间——方法体必须回到主 actor 才能读
`MountedFoldersManager.shared`，实际只多一次调度。改为直接 `await`。

锚点严格匹配，命中 0 次或多次都只 warn 不中断：这是上游代码，形态漂移时
宁可留给 xcodebuild 报错，也不要改坏。
"""

import pathlib
import sys

DETAIL = (
    'src/ios/Views/Settings/BackupDestinationDetailView.swift',
    '    /// Detached because enumerating a mounted directory is real I/O — the\n'
    '    /// folder may be a NAS or a cloud provider that has to be woken — and this\n'
    '    /// used to run synchronously inside `body`, blocking the main thread on\n'
    '    /// every redraw of the screen.\n'
    '    private func loadFolderPackages(_ f: MountedFolderEntry) async {\n'
    '        let id = f.id\n'
    '        folderPackages = await Task.detached(priority: .userInitiated) {\n'
    '            BackupDestinations.listPackages(folderId: id)\n'
    '        }.value\n'
    '    }\n',
    '    /// Awaited off `body`: enumerating a mounted directory is real I/O, and\n'
    '    /// this used to run synchronously inside `body` on every redraw.\n'
    '    /// `BackupDestinations` is `@MainActor`, so a `Task.detached` around the\n'
    '    /// call would hop straight back and only add a suspension point.\n'
    '    private func loadFolderPackages(_ f: MountedFolderEntry) async {\n'
    '        folderPackages = await BackupDestinations.listPackages(folderId: f.id)\n'
    '    }\n',
)

RESTORE = (
    'src/ios/Views/Settings/BackupRestoreView.swift',
    '        let id = folder.id\n'
    '        let found = await Task.detached(priority: .userInitiated) {\n'
    '            BackupDestinations.listPackages(folderId: id)\n'
    '        }.value\n',
    '        let found = await BackupDestinations.listPackages(folderId: folder.id)\n',
)

COMMENT_OLD = (
    '        // Enumerating a mounted share can block on I/O (it may be a NAS that\n'
    '        // has to be woken), so it is kept off the main actor — the same reason\n'
    '        // the server list detaches its rclone calls.\n'
)
COMMENT_NEW = (
    '        // Enumerating a mounted share blocks on I/O (it may be a NAS that has\n'
    '        // to be woken). The listing is main-actor isolated either way; awaiting\n'
    '        // it here is what keeps the scan out of `body`.\n'
)


def log(msg):
    print('[*] ' + msg, flush=True)


def warn(msg):
    print('[!] ' + msg, flush=True)


def patch(upstream, rel, old, new, comment=None):
    path = upstream / rel
    if not path.exists():
        warn('缺 %s' % rel)
        return 0
    text = path.read_text(encoding='utf-8')
    if new in text:
        log('%s 已修' % path.name)
        return 0
    hits = text.count(old)
    if hits != 1:
        warn('%s 锚点命中 %d 次，跳过' % (path.name, hits))
        return 0
    text = text.replace(old, new, 1)
    if comment and comment[0] in text:
        text = text.replace(comment[0], comment[1], 1)
    path.write_text(text, encoding='utf-8')
    log('%s: 去掉 detached 包装' % path.name)
    return 1


def main():
    if len(sys.argv) < 2:
        warn('缺少 upstream 参数')
        return
    upstream = pathlib.Path(sys.argv[1])
    if not (upstream / 'src/ios').is_dir():
        warn('upstream 目录无效：%s' % upstream)
        return
    total = 0
    for entry in (DETAIL, RESTORE):
        comment = (COMMENT_OLD, COMMENT_NEW) if entry is RESTORE else None
        total += patch(upstream, entry[0], entry[1], entry[2], comment)
    log('备份隔离修补 %d 处' % total)


if __name__ == '__main__':
    main()
