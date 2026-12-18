#!/usr/bin/env python3
"""Build the modern NeverEdit browser as a Linux packaged folder."""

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

DEFAULT_ICON = REPO_ROOT / 'neveredit' / 'neveredit.png'


def parse_args(argv=None):
    parser = make_base_parser(
        description='Build NeverEdit for Linux with PyInstaller (--onedir).',
        default_icon=DEFAULT_ICON,
        icon_help='.png icon file (default: neveredit/neveredit.png)',
    )
    parser.add_argument(
        '--tar', dest='make_tar', action='store_true',
        help='create a .tar.gz archive of the built application folder',
    )
    return parser.parse_args(argv)


def pyinstaller_command(args):
    # On Linux PyInstaller ignores --icon for ELF binaries; we copy the PNG
    # alongside the binary and write a .desktop entry instead.
    orig_icon = args.icon
    args.icon = None
    try:
        return base_pyinstaller_command(args)
    finally:
        args.icon = orig_icon


def write_desktop_entry(app_dir, app_name, icon_path):
    icon_name = ''
    if icon_path and icon_path.is_file():
        dest_icon = app_dir / (app_name.lower() + '.png')
        shutil.copy2(icon_path, dest_icon)
        icon_name = dest_icon.name

    desktop = (
        '[Desktop Entry]\n'
        'Type=Application\n'
        'Name={name}\n'
        'Exec=./{name}\n'
        'Icon={icon}\n'
        'Categories=Development;Game;\n'
        'Terminal=false\n'
    ).format(name=app_name, icon=icon_name)
    (app_dir / (app_name.lower() + '.desktop')).write_text(desktop, encoding='utf-8')


def main(argv=None):
    args = parse_args(argv)
    check_environment('linux', 'Linux')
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

    bin_path = app_dir / args.name
    if not bin_path.is_file():
        raise SystemExit('Expected Linux binary was not created: {}'.format(bin_path))

    write_desktop_entry(app_dir, args.name, args.icon)
    print('Built {}'.format(app_dir))

    if args.make_tar:
        archive_base = dist_dir / (args.name + '-linux')
        archive = shutil.make_archive(
            str(archive_base), 'gztar',
            root_dir=str(dist_dir),
            base_dir=app_dir.name,
        )
        print('Archived {}'.format(archive))

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
