"""Safe extraction of resources into a user-selected directory."""

import os
import re


_UNSAFE_CHARS = re.compile(r'[^A-Za-z0-9._\- ]+')


def safe_file_name(name):
    """Turn a resource name into a portable, non-traversing file name."""
    name = str(name).lower().replace('\0', '').strip()
    name = os.path.basename(name)
    name = _UNSAFE_CHARS.sub('_', name)
    name = name.strip(' .')
    return name or 'resource'


def extract_entries(library, entries, outdir, progress_cb=None, cancel_event=None):
    """Extract *entries* into *outdir* and return the written paths.

    Unlike ERFFile.extractAllEntries this does not change the process working
    directory and does not overwrite an existing file with the same name.
    """
    os.makedirs(outdir, exist_ok=True)
    written = []
    reserved = set()

    total = len(entries)
    for index, entry in enumerate(entries, 1):
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError('extraction cancelled')

        base_name = safe_file_name(entry.name)
        stem, extension = os.path.splitext(base_name)
        candidate = base_name
        suffix = 1
        while (os.path.exists(os.path.join(outdir, candidate))
               or candidate.lower() in reserved):
            candidate = '{}_{}{}'.format(stem, suffix, extension)
            suffix += 1

        target = os.path.join(outdir, candidate)
        with open(target, 'wb') as output:
            output.write(library.read_bytes(entry))
        reserved.add(candidate.lower())
        written.append(target)

        if progress_cb:
            progress_cb(index, total, entry)

    return written
