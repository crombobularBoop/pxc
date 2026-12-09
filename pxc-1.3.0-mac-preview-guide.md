# PxC on macOS: quick test guide

You need: a Mac, [PhotoCraft](https://github.com/storytold/photocraft/releases) (the macOS app), and ComfyUI running somewhere
(on this Mac, or on another computer on your network, started with `--listen`).

1. **Python 3.13:** install it from python.org (https://www.python.org/downloads/macos/, "macOS 64-bit universal2"). It brings Tk.
2. **Unpack** `pxc-1.3.0-mac-test.zip` (double-click it); you get a folder `pxc`. Move it where you want to keep it.
3. **Open Terminal in that folder:** type `cd ` (with a space), drag the `pxc` folder into the Terminal window, press Return.
4. **Set up:** `./setup-mac.sh` (to only look first: `./setup-mac.sh --check`). It makes a private Python environment, installs the
   packages and says where it found PhotoCraft.app. Copy its whole output if something fails.
5. **Start:** double-click **`PxC.command`** in the folder (the first time: right-click ▸ Open ▸ Open, because macOS asks).
   PhotoCraft opens and the PxC window appears next to it. If PhotoCraft is not found: `PHOTOCRAFT=/path/to/PhotoCraft.app ./PxC.command`.
6. **Connect ComfyUI:** gear ▸ Other settings ▸ ComfyUI address, e.g. `http://192.168.0.10:8188`; a green tick means it works.
   Then gear ▸ pick a model ▸ Download missing files (on the machine that runs ComfyUI), restart ComfyUI.
7. **Generate:** pick a function, type a prompt, press Generate (Cmd+Enter may differ; the button always works).

Please tell me: your Mac model and macOS version, what looked wrong (window, fonts, menus, right-click, copy and paste of pictures),
and for errors the Terminal output plus the file `~/.cache/pccomfy/exchange/window-start.log`.
