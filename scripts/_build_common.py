"""Shared PyInstaller helpers for macOS, Windows, and Linux build scripts."""

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = REPO_ROOT / 'scripts' / 'neveredit_app.py'
DEFAULT_CACHE_DIR = Path.home() / '.cache' / 'neveredit'
DEFAULT_BUILD_DIR = DEFAULT_CACHE_DIR / 'build'
DEFAULT_DIST_DIR = DEFAULT_CACHE_DIR / 'dist'

HIDDEN_IMPORTS = (
    'neveredit.modernui.app',
    'wx.lib.newevent',
    # Lazily imported by ViewerRegistry / 3D viewer
    'neveredit.modernui.area_scene_model',
    'neveredit.modernui.gl_renderer',
    'neveredit.modernui.object_models',
    'neveredit.modernui.tile_textures',
    'neveredit.modernui.viewer_3d',
)

EXCLUDED_MODULES = (
    'neveredit.ui',
)


def make_base_parser(description, default_icon=None, icon_help='icon file'):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        '--name', default='NeverEdit',
        help='application name (default: NeverEdit)',
    )
    parser.add_argument(
        '--dist-dir', type=Path, default=DEFAULT_DIST_DIR,
        help='output directory (default: ~/.cache/neveredit/dist)',
    )
    parser.add_argument(
        '--build-dir', type=Path, default=DEFAULT_BUILD_DIR,
        help='PyInstaller work directory (default: ~/.cache/neveredit/build)',
    )
    parser.add_argument(
        '--icon', type=Path,
        default=default_icon if (default_icon and default_icon.is_file()) else None,
        help=icon_help,
    )
    parser.add_argument(
        '--clean', action='store_true',
        help='remove build/dist output before building',
    )
    parser.add_argument(
        '--console', action='store_true',
        help='keep a console window (useful for debugging)',
    )
    parser.add_argument(
        '--dry-run', action='store_true',
        help='print the commands without running them',
    )
    return parser


def check_environment(expected_platform, label, current_platform=None):
    plat = sys.platform if current_platform is None else current_platform
    if expected_platform == 'darwin' and plat != 'darwin':
        raise SystemExit('This script builds a {} app and must run on macOS.'.format(label))
    if expected_platform == 'win32' and not plat.startswith('win'):
        raise SystemExit('This script builds a {} app and must run on Windows.'.format(label))
    if expected_platform == 'linux' and not plat.startswith('linux'):
        raise SystemExit('This script builds a {} app and must run on Linux.'.format(label))

    if importlib.util.find_spec('PyInstaller') is None:
        raise SystemExit(
            'PyInstaller is missing from {}\n'
            'Install it with: {} -m pip install -e ".[build]"'.format(
                sys.executable, sys.executable,
            )
        )

    if not LAUNCHER.is_file():
        raise SystemExit('Missing launcher: {}'.format(LAUNCHER))


def clean_output(args):
    safe_roots = (REPO_ROOT, DEFAULT_BUILD_DIR.parent.resolve())
    for directory in (args.build_dir, args.dist_dir):
        resolved = directory.expanduser().resolve()
        if not any(
            resolved != root and root in resolved.parents
            for root in safe_roots
        ):
            raise SystemExit('Refusing to remove unsafe path: {}'.format(resolved))
        if resolved.exists():
            print('Removing {}'.format(resolved))
            if not args.dry_run:
                shutil.rmtree(resolved)


def build_env():
    env = os.environ.copy()
    env['PYTHONPATH'] = os.pathsep.join(
        part for part in (str(REPO_ROOT), env.get('PYTHONPATH', '')) if part
    )
    return env


def base_pyinstaller_command(args, extra_flags=()):
    build_dir = args.build_dir.expanduser().resolve()
    dist_dir = args.dist_dir.expanduser().resolve()
    command = [
        sys.executable, '-m', 'PyInstaller',
        '--noconfirm',
        '--clean',
        '--onedir',
        '--windowed' if not args.console else '--console',
        '--name', args.name,
        '--distpath', str(dist_dir),
        '--workpath', str(build_dir),
        '--specpath', str(build_dir),
        '--paths', str(REPO_ROOT),
    ]
    for module in EXCLUDED_MODULES:
        command.extend(['--exclude-module', module])
    for module in HIDDEN_IMPORTS:
        command.extend(['--hidden-import', module])
    command.extend(extra_flags)
    if args.icon is not None:
        icon = args.icon.resolve()
        if not icon.is_file():
            raise SystemExit('Icon not found: {}'.format(icon))
        command.extend(['--icon', str(icon)])
    command.append(str(LAUNCHER))
    return command


def run(command, env):
    print('+ {}'.format(' '.join(command)))
    subprocess.run(command, cwd=str(REPO_ROOT), env=env, check=True)
