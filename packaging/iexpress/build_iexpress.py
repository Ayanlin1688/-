#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""构建 IExpress 自解压安装器（YanlinMatrix-Setup-<版本>-iexpress.exe）。

流程：读取 core/version.py 的唯一版本源 -> 洁净度门禁 -> PowerShell Compress-Archive
生成 payload.zip -> 渲染 install.cmd / uninstall.cmd / readme.txt / hash.txt /
installer.sed（cmd 与 sed 以 GBK 写盘）-> 调用系统 IExpress 编译 -> 校验产物并打印 SHA256。

用法：python -X utf8 packaging/iexpress/build_iexpress.py
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IEXPRESS_DIR = ROOT / 'packaging' / 'iexpress'
PAYLOAD_DIR = IEXPRESS_DIR / 'payload'
DIST_DIR = ROOT / 'packaging' / 'dist'
BUNDLE_DIR = DIST_DIR / 'YanlinMatrix'
CMD_ENCODING = 'gbk'  # 目标机是中文 Windows，cmd.exe 默认代码页 936
MIN_OUTPUT_BYTES = 50 * 1024 * 1024
PLACEHOLDER_RE = re.compile(r'__[A-Z][A-Z0-9_]*__')

# 洁净门禁：除 scripts/check_release_clean.py 的规则外，安装器专属禁止项。
EXTRA_FORBIDDEN = frozenset({'portable.flag', 'data', 'tests', 'temp', 'screenshots'})


def fail(message: str) -> None:
    raise SystemExit(f'[build] 失败：{message}')


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def read_version_info() -> tuple[str, str]:
    """用 AST 读取版本常量，避免执行模块代码。"""
    source = (ROOT / 'core' / 'version.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in ('APP_VERSION', 'APP_NAME'):
                try:
                    values[target.id] = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    pass
    version = values.get('APP_VERSION')
    app_name = values.get('APP_NAME')
    if not isinstance(version, str) or not re.fullmatch(r'\d+\.\d+\.\d+', version):
        fail(f'无法从 core/version.py 读取合法 APP_VERSION，实际为 {version!r}')
    if not isinstance(app_name, str) or not app_name:
        app_name = 'LIN AIGC 自动化客户端'
    return version, app_name


def check_bundle_clean() -> int:
    """发布洁净度：禁止本地配置/日志/截图/测试/便携标记混入 payload。"""
    sys.path.insert(0, str(ROOT))
    from scripts.check_release_clean import forbidden_reason

    if not BUNDLE_DIR.is_dir():
        fail(f'payload 源目录不存在：{BUNDLE_DIR}')
    hits = []
    count = 0
    for path in sorted(BUNDLE_DIR.rglob('*')):
        if not path.is_file():
            continue
        count += 1
        relative = path.relative_to(BUNDLE_DIR).as_posix()
        parts = tuple(part.casefold() for part in path.relative_to(BUNDLE_DIR).parts)
        reason = forbidden_reason(relative)
        if reason is None and EXTRA_FORBIDDEN.intersection(parts):
            reason = '安装器禁止项'
        if reason:
            hits.append(f'{relative}：{reason}')
    if count == 0:
        hits.append('payload 源目录为空')
    if hits:
        fail('payload 含禁止分发的文件：\n    ' + '\n    '.join(hits[:30]))
    print(f'[build] 洁净门禁通过：payload 源文件 {count} 个')
    return count


def ps_quote(value: str) -> str:
    """PowerShell 单引号字符串转义。"""
    return "'" + value.replace("'", "''") + "'"


def run(command: list[str], description: str, timeout: int) -> subprocess.CompletedProcess:
    print(f'[build] {description}')
    try:
        result = subprocess.run(
            command,
            cwd=str(IEXPRESS_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='gbk',
            errors='replace',
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        fail(f'{description} 超时（{timeout}s）：{error}')
    except OSError as error:
        fail(f'{description} 无法启动：{error}')
    if result.stdout.strip():
        print(result.stdout.rstrip())
    if result.stderr.strip():
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode != 0:
        fail(f'{description} 返回码 {result.returncode}')
    return result


def render(template_name: str, mapping: dict[str, str], target: Path, encoding: str) -> None:
    text = (IEXPRESS_DIR / template_name).read_text(encoding='utf-8')
    for key, value in mapping.items():
        text = text.replace(key, value)
    leftovers = sorted(set(PLACEHOLDER_RE.findall(text)))
    if leftovers:
        fail(f'{template_name} 存在未替换占位符：{", ".join(leftovers)}')
    target.parent.mkdir(parents=True, exist_ok=True)
    # cmd.exe 对 UTF-8 模板渲染出的 LF-only 批次文件会错行解析（尤其中文 GBK 行），
    # 落盘统一为 CRLF，否则 install.cmd / uninstall.cmd 在目标机无法执行。
    payload = text.replace('\r\n', '\n').replace('\n', '\r\n').encode(encoding)
    target.write_bytes(payload)
    print(f'[build] 已生成 {target.name}（{encoding} 编码，CRLF，{target.stat().st_size} 字节）')


def main() -> int:
    version, app_name = read_version_info()
    print(f'[build] 版本源：core/version.py -> APP_VERSION={version}，APP_NAME={app_name}')

    exe_source = BUNDLE_DIR / 'YanlinMatrix.exe'
    if not exe_source.is_file():
        fail(f'找不到主程序：{exe_source}，请先执行 PyInstaller 打包')
    icon_source = BUNDLE_DIR / '_internal' / 'assets' / 'app.ico'
    if not icon_source.is_file():
        fail(f'找不到图标：{icon_source}')

    output_exe = DIST_DIR / f'YanlinMatrix-Setup-{version}-iexpress.exe'
    check_bundle_clean()
    PAYLOAD_DIR.mkdir(parents=True, exist_ok=True)

    # payload.zip：用 -Path 通配符放入目录内容，解压到 TARGET 后相对路径才是 YanlinMatrix.exe / _internal/。
    zip_path = PAYLOAD_DIR / 'payload.zip'
    if zip_path.exists():
        zip_path.unlink()
    powershell = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'),
                              'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    if not Path(powershell).is_file():
        fail(f'找不到 Windows PowerShell：{powershell}')
    ps_command = ('Compress-Archive -Path '
                  + ps_quote(str(BUNDLE_DIR) + os.sep + '*')
                  + ' -DestinationPath ' + ps_quote(str(zip_path))
                  + ' -Force -ErrorAction Stop')
    run([powershell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', ps_command],
        '压缩 payload.zip', timeout=600)
    if not zip_path.is_file():
        fail('Compress-Archive 未生成 payload.zip')
    payload_sha = sha256_file(zip_path)
    print(f'[build] payload.zip：{zip_path}（{zip_path.stat().st_size} 字节）')
    print(f'[build] payload SHA256：{payload_sha}')
    (PAYLOAD_DIR / 'hash.txt').write_text(payload_sha + '\n', encoding='ascii')

    base_mapping = {'__VERSION__': version, '__APPNAME__': app_name}
    render('install.cmd.template', base_mapping,
           PAYLOAD_DIR / 'install.cmd', CMD_ENCODING)
    render('uninstall.cmd.template', base_mapping,
           PAYLOAD_DIR / 'uninstall.cmd', CMD_ENCODING)
    render('readme.txt.template', base_mapping,
           PAYLOAD_DIR / 'readme.txt', CMD_ENCODING)

    sed_mapping = {
        '__TARGET_EXE__': str(output_exe.resolve()),
        '__SOURCE_DIR__': str(PAYLOAD_DIR.resolve()) + os.sep,
        **base_mapping,
    }
    render('installer.sed.template', sed_mapping,
           IEXPRESS_DIR / 'installer.sed', CMD_ENCODING)

    iexpress = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'),
                            'System32', 'iexpress.exe')
    if not Path(iexpress).is_file():
        fail(f'找不到系统 IExpress：{iexpress}')
    if output_exe.exists():
        output_exe.unlink()
    run([iexpress, '/N', '/Q', str(IEXPRESS_DIR / 'installer.sed')],
        '调用 IExpress 编译安装器', timeout=900)

    deadline = time.monotonic() + 30
    while not output_exe.exists() and time.monotonic() < deadline:
        time.sleep(0.5)
    if not output_exe.is_file():
        fail(f'IExpress 未生成产物：{output_exe}')
    size = output_exe.stat().st_size
    if size <= MIN_OUTPUT_BYTES:
        fail(f'产物体积异常：{size} 字节（应大于 {MIN_OUTPUT_BYTES} 字节）')
    digest = sha256_file(output_exe)
    print(f'[build] 产物：{output_exe}')
    print(f'[build] 体积：{size} 字节（{size / 1024 / 1024:.2f} MiB）')
    print(f'[build] 产物 SHA256：{digest}')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    raise SystemExit(main())
