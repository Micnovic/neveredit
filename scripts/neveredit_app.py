#!/usr/bin/env python3
"""Entry point used by PyInstaller for the macOS app bundle."""

from neveredit.modernui.app import main


if __name__ == '__main__':
    raise SystemExit(main())
