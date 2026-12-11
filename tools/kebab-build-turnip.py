#!/usr/bin/env python3
"""Cross-build Turnip (Mesa's Vulkan driver for Adreno) with houji's Darwin backend for iOS 16 (stage 3 step 1).

Runs on the Mac. Adapted from houji's archive/scripts/build-adreno-turnip-ios16.py (99beb10): the same cross
file and meson options, the same checks of the result. Its input here is the tree houji's
tools/prepare-sources.py assembles (Mesa at the pin with houji's patch and overlay), which is not a Git
checkout, so the identity is taken from the assembly's record, houji's patch and overlay, the ABI header and
the options. Nothing is downloaded: meson runs with --wrap-mode=nodownload and pkg-config is /usr/bin/false.
No phone access.

usage: kebab-build-turnip.py --source DIR --abi-dir DIR --houji DIR --meson PATH --tool-bin DIR --output DIR
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

MESA_PIN = '85fda3b36405bcaea8bffc64aa4f2651dc90770d'
OPTIONS = [
    '-Dgallium-drivers=', '-Dvulkan-drivers=freedreno', '-Dfreedreno-kmds=darwin',
    '-Dplatforms=macos', '-Dglx=disabled', '-Degl=disabled',
    '-Dgbm=disabled', '-Dopengl=false', '-Dgles1=disabled', '-Dgles2=disabled', '-Dllvm=disabled',
    '-Dshared-glapi=disabled', '-Dxmlconfig=disabled', '-Dshader-cache=disabled', '-Dtools=',
    '-Dbuild-tests=false', '-Dvideo-codecs=', '-Dvulkan-layers=', '-Dlibunwind=disabled',
    '-Dlmsensors=disabled', '-Dvalgrind=disabled', '-Dexpat=disabled', '-Dzstd=disabled',
    '-Dbuildtype=release', '-Db_ndebug=true',
]


def run(cmd, *, env=None, output=False, log=None):
    if log is not None:
        with open(log, 'w') as f:
            subprocess.run([str(x) for x in cmd], env=env, check=True, stdout=f, stderr=subprocess.STDOUT)
        return None
    result = subprocess.run([str(x) for x in cmd], env=env, check=True,
                            stdout=subprocess.PIPE if output else None,
                            stderr=subprocess.STDOUT if output else None)
    return result.stdout.decode().strip() if output else None


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key in ('source', 'abi-dir', 'houji', 'meson', 'tool-bin', 'output'):
        ap.add_argument('--' + key, type=Path, required=True)
    args = ap.parse_args()
    source, abi, houji, out = (x.resolve() for x in (args.source, args.abi_dir, args.houji, args.output))
    origin = json.loads((source / '.houji-source.json').read_text())
    if origin != {'component': 'graphics/turnip', 'revision': MESA_PIN}:
        raise SystemExit('the source is not houji\'s graphics/turnip assembly at the pin')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'build-result.json').unlink(missing_ok=True)

    env = {k: v for k, v in os.environ.items() if not k.startswith(('IR3_', 'FD_MESA_', 'NIR_', 'MESA_SHADER_', 'TU_'))}
    env.pop('DYLD_LIBRARY_PATH', None)
    # bison 3.8 (keg-only) and the venv's meson and Python ahead of macOS's bison 2.3
    env['PATH'] = str(args.meson.resolve().parent) + ':' + str(args.tool_bin.resolve()) + ':/opt/homebrew/bin:' + env['PATH']
    sdk = run(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], output=True)
    find = lambda tool: run(['xcrun', '--sdk', 'iphoneos', '--find', tool], output=True)
    cc, cxx = find('clang'), find('clang++')
    flags = ['-target', 'arm64-apple-ios16.0', '-isysroot', sdk, '-fstack-protector-strong']
    cross = out / 'ios.cross'
    cross.write_text('[binaries]\n' + ''.join(f'{k} = {v!r}\n' for k, v in {
        'c': cc, 'cpp': cxx, 'objc': cc, 'ar': find('ar'), 'strip': find('strip'), 'pkg-config': '/usr/bin/false',
    }.items()) + "[host_machine]\nsystem = 'darwin'\ncpu_family = 'aarch64'\ncpu = 'arm64'\nendian = 'little'\n"
        '[properties]\nneeds_exe_wrapper = true\n[built-in options]\n' +
        ''.join(f'{key} = {flags!r}\n' for key in ('c_args', 'cpp_args', 'objc_args', 'c_link_args', 'cpp_link_args', 'objc_link_args')))

    options = OPTIONS + ['-Dtu-darwin-abi-dir=' + str(abi)]
    lock = houji / 'sources.lock.json'
    patch = houji / 'graphics/turnip/patches/local.patch'
    overlay = houji / 'graphics/turnip/overlay'
    identity = {
        'mesa_revision': MESA_PIN,
        'houji_lock_sha256': digest(lock),
        'patch_sha256': digest(patch),
        'overlay_sha256': {str(f.relative_to(overlay)): digest(f) for f in sorted(overlay.rglob('*')) if f.is_file()},
        'abi_sha256': digest(abi / 'NativeAdrenoABI.h'), 'target': 'arm64-apple-ios16.0',
        'compiler': run([cxx, '--version'], output=True), 'options': options,
    }
    source_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    options += ['-Dtu-builtin-source-id=' + source_id, '-Dtu-builtin-pack-header=']
    (out / 'source-identity.json').write_text(json.dumps(identity, indent=2) + '\n')
    env.update(CC=cc, CXX=cxx, CFLAGS='', CXXFLAGS='', CPPFLAGS='', LDFLAGS='')

    build = out / 'build'
    setup = [args.meson, 'setup', build, source, '--cross-file', cross, '--wrap-mode=nodownload']
    if (build / 'build.ninja').exists():
        setup = [args.meson, 'setup', '--reconfigure', '--clearcache', build, source,
                 '--cross-file', cross, '--wrap-mode=nodownload']
    run([*setup, *options], env=env, log=out / 'meson-setup.log')
    print('meson setup passed', flush=True)
    run(['ninja', '-C', build, '-j8', 'src/freedreno/vulkan/libvulkan_freedreno.dylib'], env=env, log=out / 'ninja.log')
    print('ninja passed', flush=True)

    library = out / 'libvulkan_freedreno.dylib'
    shutil.copy2(build / 'src/freedreno/vulkan/libvulkan_freedreno.dylib', library)
    run(['install_name_tool', '-id', '/usr/lib/libvulkan_freedreno.dylib', library])
    run(['strip', '-x', library])
    symbols = run(['nm', '-gU', library], output=True)
    if ' T _vk_icdGetInstanceProcAddr' not in symbols or ' T _vkGetInstanceProcAddr' not in symbols:
        raise SystemExit('Turnip Vulkan entrypoints are missing')
    commands = run(['otool', '-l', library], output=True)
    if 'version 16.0' not in commands and 'minos 16.0' not in commands:
        raise SystemExit('expected iOS 16.0 minimum')
    run(['codesign', '--force', '--sign', '-', '--pagesize', '4096', '--identifier', 'org.blu-sharky.turnip', library])
    run(['codesign', '--verify', '--strict', library])
    signature = run(['codesign', '-d', '--verbose=4', library], output=True)
    cdhash = next((line.split('=', 1)[1] for line in signature.splitlines() if line.startswith('CDHash=')), None)
    result = {
        'component': 'Turnip Darwin (houji) for iOS 16', 'source_id': source_id, 'mesa_revision': MESA_PIN,
        'library': library.name, 'sha256': digest(library), 'bytes': library.stat().st_size, 'cdhash': cdhash,
        'abi_sha256': identity['abi_sha256'], 'target': 'arm64-apple-ios16.0',
        'linked_libraries': run(['otool', '-L', library], output=True).splitlines()[1:],
        'hardware_tested': False, 'phone_accessed': False,
    }
    (out / 'build-result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'sha256': result['sha256'], 'bytes': result['bytes'], 'cdhash': cdhash}))


if __name__ == '__main__':
    main()
