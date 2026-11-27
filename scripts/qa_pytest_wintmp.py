"""QA-only pytest plugin: create temp dirs with a normal ACL on Windows.

The DSH file sandbox grants write access to directories created under the
workspace with a normal inheritance ACE.  pytest creates its basetemp and
numbered dirs with ``mode=0o700``; on this host that yields a DACL without the
sandbox SID, so every later ``mkdir``/write inside it is denied.  Dropping the
mode argument lets the directory inherit the workspace ACL.

Loaded only via ``-p qa_pytest_wintmp`` from the QA command line; it is not
imported by the application or by a plain ``pytest`` run.
"""
from __future__ import annotations

import pathlib

_ORIGINAL_MKDIR = pathlib.Path.mkdir


def _mkdir(self, mode: int = 0o777, parents: bool = False, exist_ok: bool = False):
    # Windows ignores POSIX bits for files; passing 0o700 here only narrows the
    # inherited DACL and breaks the sandbox grant.
    return _ORIGINAL_MKDIR(self, 0o777, parents=parents, exist_ok=exist_ok)


pathlib.Path.mkdir = _mkdir
