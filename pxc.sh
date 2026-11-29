#!/usr/bin/env bash
# Starts PhotoCraft with the control channel for PxC, then opens the PxC window (Linux counterpart of
# the Windows shortcut). Close PhotoCraft first if it is already running without --control.
# Environment: PHOTOCRAFT (path to the photocraft binary; else it is searched), PYTHON (interpreter if there is neither python/ nor .venv)
cd "$(dirname "$(readlink -f "$0")")" || exit 1
if [ -x python/bin/python3 ]; then          # the portable folder brings its own Python (docs/plan/portable.md)
    PY=python/bin/python3
elif [ -x .venv/bin/python ]; then
    PY=.venv/bin/python
else
    PY="${PYTHON:-python3}"
fi
exec "$PY" pxc.pyw "$@"
