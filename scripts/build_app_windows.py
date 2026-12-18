#!/usr/bin/env python3
"""Build the modern NeverEdit browser as a Windows packaged folder."""

import shutil

from _build_common import (
    REPO_ROOT,
    base_pyinstaller_command,
    build_env,
    check_environment,
    clean_output,
    make_base_parser,
    run,
)

DEFAULT_ICON = REPO_ROOT / 'neveredit' / 'neveredit.ico'


def parse_args(argv=None):
    parser = make_base_parser(
        description='Build NeverEdit for Windows with PyInstaller (--onedir).',
        default_icon=DEFAULT_ICON,
        icon_help='.ico file (default: neveredit/neveredit.ico)',
    )
    parser.add_argument(
        '--zip', dest='make_zip', action='store_true',
        help='create a .zip archive of the built application folder',
    )
    return parser.parse_args(argv)


def pyinstaller_command(args):
    return base_pyinstaller_command(args)


def main(argv=None):
    args = parse_args(argv)
    check_environment('win32', 'Windows')
    if args.clean:
        clean_output(args)

    env = build_env()
    command = pyinstaller_command(args)
    dist_dir = args.dist_dir.expanduser().resolve()
    app_dir = dist_dir / args.name

    if args.dry_run:
        print('+ {}'.format(' '.join(command)))
        return 0

    run(command, env)

    exe_path = app_dir / (args.name + '.exe')
    if not exe_path.is_file():
        raise SystemExit('Expected Windows executable was not created: {}'.format(exe_path))

    print('Built {}'.format(app_dir))

    if args.make_zip:
        archive_base = dist_dir / (args.name + '-windows')
        archive = shutil.make_archive(
            str(archive_base), 'zip',
            root_dir=str(dist_dir),
            base_dir=app_dir.name,
        )
        print('Archived {}'.format(archive))

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
