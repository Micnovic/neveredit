"""wx-free module backup helper with automatic rotation."""

from datetime import datetime
import os
import shutil
from typing import Optional


def create_module_backup(
    module_path,
    backup_dir=None,
    max_backups: int = 5,
) -> Optional[str]:
    """Create a timestamped backup of *module_path* (file or directory) and prune old ones."""
    if not module_path:
        return None
    src = os.path.abspath(str(module_path))
    if not os.path.exists(src):
        return None
    parent = os.path.dirname(src)
    base = os.path.basename(src)
    dest_dir = os.path.abspath(str(backup_dir)) if backup_dir else os.path.join(parent, '.neveredit_backups')
    os.makedirs(dest_dir, exist_ok=True)

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup_name = '{}.{}.bak'.format(base, stamp)
    dest = os.path.join(dest_dir, backup_name)
    seq = 0
    while os.path.exists(dest):
        seq += 1
        backup_name = '{}.{}-{:03d}.bak'.format(base, stamp, seq)
        dest = os.path.join(dest_dir, backup_name)
    if os.path.isdir(src):
        shutil.copytree(src, dest)
    else:
        shutil.copy2(src, dest)

    limit = max(1, int(max_backups or 1))
    prefix = base + '.'
    existing = sorted(
        os.path.join(dest_dir, name)
        for name in os.listdir(dest_dir)
        if name.startswith(prefix) and name.endswith('.bak')
    )
    while len(existing) > limit:
        oldest = existing.pop(0)
        try:
            if os.path.isdir(oldest):
                shutil.rmtree(oldest)
            else:
                os.remove(oldest)
        except OSError:
            pass
    return dest
