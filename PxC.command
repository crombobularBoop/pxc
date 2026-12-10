#!/usr/bin/env bash
# Starts PhotoCraft with the control channel for PxC, then opens the PxC window (macOS: double-click in Finder; the
# counterpart of pxc.sh, without readlink -f, which macOS has only since 12.3). Run ./setup-mac.sh first.
# Environment: PHOTOCRAFT (PhotoCraft.app or the binary in it; else it is searched), PYTHON (interpreter if there is no .venv)
cd "$(dirname "$0")" || exit 1
if [ -x .venv/bin/python ]; then
    PY=.venv/bin/python
else
    PY="${PYTHON:-python3}"
fi
exec "$PY" pxc.pyw "$@"
