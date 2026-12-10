#!/usr/bin/env bash
# Sets up PxC on macOS (macOS counterpart of setup-linux.sh; docs/plan/mac.md M1, not yet tested on a real Mac): finds a
# Python 3.10+ with tkinter and venv, makes .venv, installs the packages, looks for PhotoCraft.app and makes PxC.command
# startable. It never installs anything outside this folder: when something is missing it says what to install and stops.
#
#   ./setup-mac.sh [--check] [--help]
#
#   --check    only look: shows the steps and what each would do, changes nothing
#
# Environment: PYTHON (interpreter to use), VENV_DIR (default: .venv next to this script)
# Best Python: the installer "macOS 64-bit universal2" from python.org (it brings Tk). Homebrew's Python needs python-tk.
# Written for the bash 3.2 that macOS brings (no readlink -f before macOS 12.3).

APP_NAME="PxC"
PACKAGES="pillow numpy websocket-client tkinterdnd2"     # for the messages; the versions are in requirements.txt
PYTHON_URL="https://www.python.org/downloads/macos/"
STEPS=5

# Prints the first interpreter that is Python 3.10+ with tkinter, venv and ensurepip; nothing if there is none.
# /usr/bin/python3 of the Command Line Tools is 3.9: it is tried last and fails the version check.
pick_python() {
    local c
    for c in "${PYTHON:-}" python3.13 python3.12 python3.11 python3.14 python3.10 python3; do
        [ -n "$c" ] && command -v "$c" >/dev/null 2>&1 || continue
        if "$c" -c 'import sys, tkinter, venv, ensurepip; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
            command -v "$c"
            return 0
        fi
    done
    return 1
}

# What is missing in python3 (for the message).
diagnose() {
    local c=python3
    command -v "$c" >/dev/null 2>&1 || { echo "python3 is not installed."; return; }
    "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null || echo "python3 is older than 3.10 ($(command -v "$c"))."
    "$c" -c 'import tkinter' 2>/dev/null || echo "python3 has no tkinter (Homebrew: brew install python-tk)."
    "$c" -c 'import venv, ensurepip' 2>/dev/null || echo "python3 has no venv/ensurepip."
}

# Prints the title of a step, so you see what is going on: "[2/5] Virtual environment".
step() {
    echo
    echo "[$1/$STEPS] $2"
}

usage() {
    echo "Usage: ./setup-mac.sh [--check] [--help]"
    echo "  --check    only look: shows the steps and what each would do, changes nothing"
}

main() {
    local check=0 here py venv arg pc
    for arg in "$@"; do
        case "$arg" in
            --check) check=1 ;;
            --help|-h) usage; return 0 ;;
            *) echo "Unknown option: $arg"; usage; return 1 ;;
        esac
    done
    here="$(cd "$(dirname "$0")" && pwd)" || exit 1
    cd "$here" || exit 1
    venv="${VENV_DIR:-$here/.venv}"
    if [ "$(uname -s)" != "Darwin" ]; then
        echo "This is the macOS setup. On Linux run ./setup-linux.sh, on Windows setup-windows.bat."
        exit 1
    fi

    echo "Setup of $APP_NAME on macOS: 1 Python, 2 virtual environment, 3 packages, 4 PhotoCraft, 5 starter PxC.command."
    [ "$check" = 1 ] && echo "(--check: nothing is changed, the steps only say what they would do.)"

    step 1 "Python 3.10+ with tkinter and venv"
    if ! py="$(pick_python)"; then
        echo "No Python 3.10+ with tkinter and venv found."
        diagnose
        echo "Install Python 3.13 from $PYTHON_URL (installer \"macOS 64-bit universal2\"), then run this again."
        exit 1
    fi
    echo "Using Python: $py ($("$py" -c 'import platform, tkinter; print(platform.python_version(), "with Tk", tkinter.TkVersion)'))"

    step 2 "Virtual environment ($venv)"
    if [ -x "$venv/bin/python" ]; then
        echo "It exists already."
    elif [ "$check" = 1 ]; then
        echo "Would create it with $py."
    else
        "$py" -m venv "$venv" || { echo "Could not create $venv"; exit 1; }
        echo "Created."
    fi
    if [ -x "$venv/bin/python" ] && ! "$venv/bin/python" -c 'import tkinter' >/dev/null 2>&1; then
        echo "The virtual environment has no tkinter. Remove $venv and run this again."
        exit 1
    fi

    step 3 "Packages from requirements.txt: $PACKAGES"
    if [ "$check" = 1 ]; then
        echo "Would install them into the virtual environment with pip."
    else
        "$venv/bin/python" -m pip install -r "$here/requirements.txt" || { echo "pip install failed. Check the messages above."; exit 1; }
    fi

    step 4 "PhotoCraft"
    if [ -x "$venv/bin/python" ]; then
        pc="$("$venv/bin/python" -c 'from pccomfy import launcher; print(launcher.find_photocraft() or "")' 2>/dev/null)"
    else
        pc="$("$py" -c 'from pccomfy import launcher; print(launcher.find_photocraft() or "")' 2>/dev/null)"
    fi
    if [ -n "$pc" ]; then
        echo "Found: $pc"
    else
        echo "PhotoCraft.app not found in /Applications, ~/Applications, Downloads or Desktop."
        echo "  Install it, or start PxC with PHOTOCRAFT=/path/to/PhotoCraft.app ./PxC.command"
    fi

    step 5 "Starter PxC.command"
    if [ "$check" = 1 ]; then
        echo "Would make PxC.command and pxc.sh executable."
    else
        chmod +x "$here/PxC.command" "$here/pxc.sh" 2>/dev/null
        echo "Done. Double-click PxC.command in Finder (the first time: right-click, Open, if macOS asks)."
    fi
    echo
    if [ "$check" = 1 ]; then
        echo "Check done, nothing was changed."
        return 0
    fi
    echo "ComfyUI may run on this Mac or on another computer: set its address in PxC under Other settings > ComfyUI address."
    echo "One ComfyUI custom node pack: ComfyUI-KJNodes. Its Color Match node is used by Upscale with Flux 3, by the tiles of Upscale with Flux 2 (always on) and Fibo. Without it Flux 2 is locked and the other Upscale runs cannot start."
    echo "Install it from the ComfyUI Manager or from https://github.com/kijai/ComfyUI-KJNodes . If you have it already, do nothing."
    echo
    echo "Setup done. Start $APP_NAME with PxC.command (double-click) or ./PxC.command in the Terminal."
}

# Run main only when the file is executed, not when a test sources it.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
