"""macOS 打包预留脚本（需在 macOS 上运行）。

Windows 发布仍使用 ``packaging/build_release.py``；此脚本只负责把同一套
PyQt5 入口打成 ``YanlinMatrix.app``，可选再封装为 dmg。当前不生成签名，
正式分发前需由 Apple Developer 证书完成 codesign/notarization。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / 'packaging' / 'dist'
BUILD = ROOT / 'packaging' / 'build' / 'macos'
APP_NAME = 'YanlinMatrix'


def _require_macos() -> None:
    if sys.platform != 'darwin':
        raise SystemExit('build_macos.py 只能在 macOS 上运行；Windows 请用 build_release.py')


def build_app(clean: bool) -> Path:
    import PyInstaller.__main__ as pyi
    _require_macos()
    if clean:
        shutil.rmtree(BUILD, ignore_errors=True)
        shutil.rmtree(DIST / f'{APP_NAME}.app', ignore_errors=True)
    DIST.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    args = [
        str(ROOT / 'main.py'),
        '--noconfirm', '--clean', '--windowed', '--onedir',
        '--name', APP_NAME,
        '--osx-bundle-identifier', 'com.yanlin.matrix',
        '--distpath', str(DIST), '--workpath', str(BUILD / 'work'),
        '--specpath', str(BUILD),
        '--collect-all', 'qfluentwidgets',
        '--collect-all', 'imageio_ffmpeg',
        '--collect-submodules', 'core.ecommerce',
        '--hidden-import', 'assets',
        '--hidden-import', 'ui.pages.ecommerce_page',
        '--hidden-import', 'ui.pages.ecommerce_batch_page',
        '--hidden-import', 'ui.components.ecommerce_result_panel',
        '--hidden-import', 'ui.components.ecommerce_history_panel',
        '--hidden-import', 'ui.components.ecommerce_task_list',
        '--hidden-import', 'ui.components.platform_preview_dialog',
        '--hidden-import', 'ui.components.image_upload_grid',
        '--hidden-import', 'ui.components.image_pickers',
        '--hidden-import', 'ui.components.image_lightbox',
        '--hidden-import', 'ui.i18n_helpers',
    ]
    for filename in ('app.png', 'app-small.png', 'app-512.png', 'ecommerce_platforms.json'):
        asset = ROOT / 'assets' / filename
        args += ['--add-data', f'{asset}:assets']
    pyi.run(args)
    app = DIST / f'{APP_NAME}.app'
    if not app.is_dir():
        raise SystemExit(f'构建失败：未找到 {app}')
    return app


def build_dmg(app: Path) -> Path:
    _require_macos()
    target = DIST / f'{APP_NAME}.dmg'
    if target.exists():
        target.unlink()
    subprocess.run(
        ['hdiutil', 'create', '-volname', APP_NAME, '-srcfolder', str(app),
         '-ov', '-format', 'UDZO', str(target)],
        check=True,
    )
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description='Build the macOS app/dmg scaffold.')
    parser.add_argument('--no-clean', action='store_true', help='reuse PyInstaller work dir')
    parser.add_argument('--dmg', action='store_true', help='also create a dmg')
    args = parser.parse_args()
    app = build_app(clean=not args.no_clean)
    print(f'[macos] app: {app}')
    if args.dmg:
        print(f'[macos] dmg: {build_dmg(app)}')
    print('[macos] 未签名；正式发布前请完成 codesign + notarization')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
