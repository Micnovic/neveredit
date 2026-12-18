#!/usr/bin/env python3
"""Build the modern NeverEdit browser as a macOS .app bundle."""

import shutil
from pathlib import Path

from _build_common import (
    REPO_ROOT,
    base_pyinstaller_command,
    build_env,
    check_environment,
    clean_output,
    make_base_parser,
    run,
)

DEFAULT_ICON = REPO_ROOT / 'neveredit' / 'neveredit.icns'


def parse_args(argv=None):
    parser = make_base_parser(
        description='Build NeverEdit.app for macOS with PyInstaller.',
        default_icon=DEFAULT_ICON,
        icon_help='.icns file (default: neveredit/neveredit.icns)',
    )
    parser.add_argument(
        '--bundle-id', default='org.neveredit.modern',
        help='macOS bundle identifier',
    )
    parser.add_argument(
        '--no-codesign', action='store_true',
        help='skip ad-hoc codesigning of the finished bundle',
    )
    parser.add_argument(
        '--zip', dest='make_zip', action='store_true',
        help='create a .zip archive of the built .app bundle',
    )
    return parser.parse_args(argv)


def pyinstaller_command(args):
    return base_pyinstaller_command(
        args,
        extra_flags=('--osx-bundle-identifier', args.bundle_id),
    )


def codesign_command(app_path):
    return ['codesign', '--force', '--deep', '--sign', '-', str(app_path)]


def main(argv=None):
    args = parse_args(argv)
    check_environment('darwin', 'macOS')
    if args.clean:
        clean_output(args)

    env = build_env()
    command = pyinstaller_command(args)
    app_path = args.dist_dir.expanduser().resolve() / (args.name + '.app')

    if args.dry_run:
        print('+ {}'.format(' '.join(command)))
        if not args.no_codesign:
            print('+ {}'.format(' '.join(codesign_command(app_path))))
        return 0

    run(command, env)

    if not app_path.is_dir():
        raise SystemExit('Expected app bundle was not created: {}'.format(app_path))

    if not args.no_codesign and shutil.which('codesign') is not None:
        run(codesign_command(app_path), env)

    print('Built {}'.format(app_path))

    if args.make_zip:
        archive = app_path.parent / (args.name + '-macos.zip')
        if archive.exists():
            archive.unlink()
        ditto = shutil.which('ditto')
        if ditto is not None:
            run([ditto, '-c', '-k', '--sequesterRsrc', '--keepParent', str(app_path), str(archive)], env)
        else:
            shutil.make_archive(
                str(archive.with_suffix('')), 'zip',
                root_dir=str(app_path.parent),
                base_dir=app_path.name,
            )
        print('Archived {}'.format(archive))

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
