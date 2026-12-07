#!/usr/bin/env python3
"""Build the modern NeverEdit browser as a macOS .app bundle.

Use the same virtualenv that contains wxPython:

    ~/.venvs/neveredit/bin/python -m pip install -e ".[build]"
    ~/.venvs/neveredit/bin/python scripts/build_app.py

The result is ``dist/NeverEdit.app``. The script deliberately runs PyInstaller
through the current interpreter so it cannot accidentally use a different
Python installation.
"""

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path


# Resolve paths from the script location, not the current working directory,
# so the build works when invoked from anywhere.
REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = REPO_ROOT / 'scripts' / 'neveredit_app.py'
DEFAULT_ICON = REPO_ROOT / 'neveredit' / 'neveredit.icns'
DEFAULT_CACHE_DIR = Path.home() / '.cache' / 'neveredit'
DEFAULT_BUILD_DIR = DEFAULT_CACHE_DIR / 'build'
DEFAULT_DIST_DIR = DEFAULT_CACHE_DIR / 'dist'


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description='Build NeverEdit.app with PyInstaller.',
    )
    parser.add_argument('--name', default='NeverEdit',
                        help='bundle/application name (default: NeverEdit)')
    parser.add_argument('--bundle-id', default='org.neveredit.modern',
                        help='macOS bundle identifier')
    parser.add_argument('--dist-dir', type=Path, default=DEFAULT_DIST_DIR,
                        help='directory that will contain the .app bundle (default: ~/.cache/neveredit/dist)')
    parser.add_argument('--build-dir', type=Path, default=DEFAULT_BUILD_DIR,
                        help='PyInstaller work directory (default: ~/.cache/neveredit/build)')
    parser.add_argument('--icon', type=Path,
                        default=DEFAULT_ICON if DEFAULT_ICON.is_file() else None,
                        help='.icns file (default: neveredit/neveredit.icns)')
    parser.add_argument('--clean', action='store_true',
                        help='remove build/dist output before building')
    parser.add_argument('--console', action='store_true',
                        help='keep a console window (useful for debugging)')
    parser.add_argument('--no-codesign', action='store_true',
                        help='skip ad-hoc codesigning of the finished bundle')
    parser.add_argument('--dry-run', action='store_true',
                        help='print the commands without running them')
    return parser.parse_args(argv)


def check_environment():
    # The bundle format and codesign step are macOS-specific.
    if sys.platform != 'darwin':
        raise SystemExit('This script builds a macOS .app and must run on macOS.')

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
        # Never delete the checkout itself (or an unrelated directory) when
        # --clean is combined with a custom --dist-dir/--build-dir.
        if not any(
            resolved != root and root in resolved.parents
            for root in safe_roots
        ):
            raise SystemExit('Refusing to remove unsafe path: {}'.format(resolved))
        if resolved.exists():
            print('Removing {}'.format(resolved))
            if not args.dry_run:
                shutil.rmtree(resolved)


def pyinstaller_command(args):
    build_dir = args.build_dir.expanduser().resolve()
    dist_dir = args.dist_dir.expanduser().resolve()
    # --onedir + --windowed is the supported way to get a real .app bundle on
    # macOS. Console mode is kept as an opt-in debugging aid.
    command = [
        sys.executable, '-m', 'PyInstaller',
        '--noconfirm',
        '--clean',
        '--onedir',
        '--windowed' if not args.console else '--console',
        '--name', args.name,
        '--osx-bundle-identifier', args.bundle_id,
        '--distpath', str(dist_dir),
        '--workpath', str(build_dir),
        # Keep the generated .spec inside build/ instead of cluttering the repo.
        '--specpath', str(build_dir),
        # The editable install leaves the package in the source tree.
        '--paths', str(REPO_ROOT),
        # The Python 2 legacy UI is ported only for reference; it is not part
        # of the modern bundle and pulls in obsolete OpenGL/wx dependencies.
        '--exclude-module', 'neveredit.ui',
        # These are imported dynamically or through wx helpers, so make sure
        # PyInstaller's dependency analysis does not drop them.
        '--hidden-import', 'neveredit.modernui.app',
        '--hidden-import', 'wx.lib.newevent',
        # These modules are imported lazily by ViewerRegistry and would
        # otherwise be dropped from the frozen bundle.
        '--hidden-import', 'neveredit.modernui.area_scene_model',
        '--hidden-import', 'neveredit.modernui.gl_renderer',
        '--hidden-import', 'neveredit.modernui.object_models',
        '--hidden-import', 'neveredit.modernui.tile_textures',
        '--hidden-import', 'neveredit.modernui.viewer_3d',
    ]
    if args.icon is not None:
        icon = args.icon.resolve()
        if not icon.is_file():
            raise SystemExit('Icon not found: {}'.format(icon))
        command.extend(['--icon', str(icon)])
    command.append(str(LAUNCHER))
    return command


def codesign_command(app_path):
    # Ad-hoc signature ("-") is enough for a locally built app; no Developer
    # ID is required. Pass --no-codesign to skip this entirely.
    return ['codesign', '--force', '--deep', '--sign', '-', str(app_path)]


def run(command, env):
    print('+ {}'.format(' '.join(command)))
    subprocess.run(command, cwd=str(REPO_ROOT), env=env, check=True)


def main(argv=None):
    args = parse_args(argv)
    check_environment()
    if args.clean:
        clean_output(args)

    env = os.environ.copy()
    # Reinforce the source tree on PYTHONPATH so the launcher imports the same
    # package that PyInstaller just analysed, even with an editable install.
    env['PYTHONPATH'] = os.pathsep.join(
        part for part in (str(REPO_ROOT), env.get('PYTHONPATH', '')) if part
    )

    command = pyinstaller_command(args)
    # --dry-run still validates the environment and icon, but only prints the
    # PyInstaller and codesign commands it would execute.
    if args.dry_run:
        print('+ {}'.format(' '.join(command)))
        print('+ {}'.format(' '.join(codesign_command(
            args.dist_dir.resolve() / (args.name + '.app'),
        ))))
        return 0

    run(command, env)

    # PyInstaller names the windowed bundle "<name>.app" inside --distpath.
    app_path = args.dist_dir.resolve() / (args.name + '.app')
    if not app_path.is_dir():
        raise SystemExit('Expected app bundle was not created: {}'.format(app_path))

    # Re-sign after COLLECT so the final bundle is runnable without Gatekeeper
    # complaining about an unsealed copy.
    if not args.no_codesign and shutil.which('codesign') is not None:
        run(codesign_command(app_path), env)

    print('Built {}'.format(app_path))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
