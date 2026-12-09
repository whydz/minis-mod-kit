"""FuckEngine.dylib 模板编译 —— 拆出以控制 install_reverse_runtime 体积。"""
import pathlib
import shutil
import subprocess


def build_template(kit, targets, log, warn):
    """编译 FuckEngine.dylib（含 __DATA,__fuckeng_hk）。失败不阻断。"""
    engine = kit / 'features' / '04-hook-compiler' / 'src' / 'Engine'
    source = engine / 'FuckEngine.m'
    stub = engine / 'FuckEngineStub.m'
    if not source.exists() or not stub.exists():
        warn('缺 FuckEngine 源码，跳过模板编译')
        return False
    if shutil.which('xcrun') is None:
        warn('无 xcrun，跳过模板编译')
        return False

    try:
        sdk = subprocess.run(
            ['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'],
            capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, OSError) as exc:
        warn('取 SDK 失败：%s' % exc)
        return False

    built = False
    for out_dir in targets:
        output = out_dir / 'FuckEngine.dylib'
        command = [
            'xcrun', '-sdk', 'iphoneos', 'clang',
            '-arch', 'arm64', '-miphoneos-version-min=16.0',
            '-dynamiclib', '-fobjc-arc', '-Os',
            '-isysroot', sdk, '-framework', 'Foundation',
            '-install_name', '@rpath/FuckEngine.dylib',
            '-o', str(output), str(source), str(stub),
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            warn('模板编译失败（不阻断）：\n%s' % (result.stderr or '')[-800:])
            return False
        try:
            output.chmod(0o755)
        except OSError:
            pass
        verify = subprocess.run(
            ['xcrun', '-sdk', 'iphoneos', 'llvm-objdump',
             '--macho', '-h', str(output)],
            capture_output=True, text=True)
        if '__fuckeng_hk' not in verify.stdout:
            warn('%s 缺 __fuckeng_hk' % output)
            return False
        log('模板 → %s' % output)
        built = True

    return built
