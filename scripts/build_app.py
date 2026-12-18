#!/usr/bin/env python3
"""Cross-platform entry point that dispatches to the OS-specific build script."""

import sys


def main(argv=None):
    if sys.platform == 'darwin':
        from build_app_macos import main as target_main
    elif sys.platform.startswith('win'):
        from build_app_windows import main as target_main
    elif sys.platform.startswith('linux'):
        from build_app_linux import main as target_main
    else:
        raise SystemExit('Unsupported platform: {}'.format(sys.platform))
    return target_main(argv)


if __name__ == '__main__':
    raise SystemExit(main())
