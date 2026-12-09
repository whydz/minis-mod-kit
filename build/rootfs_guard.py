"""alpine-rootfs.zip 占位 —— 拆出以控制 install_reverse_runtime 体积。"""
import zipfile


def ensure_rootfs_placeholder(upstream, log, warn):
    """prepare_alpine_rootfs.sh 失败时 xcodebuild 会因 alpine-rootfs.zip
    缺失而 lstat 报错。预建最小合法 zip 让编译通过；终端自动降级为
    app-native 模式。"""
    target = upstream / 'deps' / 'resources' / 'alpine-rootfs.zip'
    if target.exists():
        log('rootfs zip 已存在（%d 字节）' % target.stat().st_size)
        return False

    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                'PLACEHOLDER.txt',
                'alpine rootfs unavailable (prepare_alpine_rootfs.sh failed).\n'
                'Terminal falls back to app-native mode.\n'
                'This placeholder exists so xcodebuild lstat succeeds.\n')
        log('预建占位 alpine-rootfs.zip → %s' % target)
        return True
    except OSError as exc:
        warn('预建 rootfs 占位失败：%s' % exc)
        return False
