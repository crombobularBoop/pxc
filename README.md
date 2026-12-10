<div align="center">

<h1><img src="readme-images/logo.png" alt="PxC" width="418"></h1>

[![License: MIT or Apache-2.0](https://img.shields.io/badge/license-MIT%20%7C%20Apache--2.0-blue)](#license)
[![Platform: Windows, Linux Mint and macOS (beta)](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20Mint%20%7C%20macOS%20%28beta%29-lightgrey)](#install-on-windows)
[![Python 3.10 or newer](https://img.shields.io/badge/python-3.10%2B-blue)](#install-on-windows)

**A companion app that brings Photoshop-style generative AI to PhotoCraft, running on your own PC.**
Pick a function, type a prompt, press Generate: the result arrives as a new layer in your document.

Tested: Windows 11 · macOS (VM) · Linux Mint (X11, Cinnamon Wayland) · PhotoCraft 0.24.3 and 0.23.1 · ComfyUI 0.48.0

<img src="readme-images/plugin-window.webp" alt="The PxC window on PhotoCraft: Text to Image with MOSS Image, two sparrows in Christmas hats on a fir branch" width="900">

[Examples](#examples) · [Features](#features) · [Before you start](#before-you-start) · [Install on Windows](#install-on-windows) · [Install on Linux](#install-on-linux) · [Install on macOS](#install-on-macos-beta) · [Update](#update) · [Model downloads](#model-downloads) · [Functions](#functions-at-a-glance) · [Help](#help) · [Manual install](#manual-install-and-known-limitations)

</div>

Many test rounds went into PxC, written with the help of Claude Code. Coming from graphic design, I built it for real work: it is already in professional use as a local stand-in for Photoshop's generative functions. I use PxC every day and keep developing it, so bug reports and ideas go straight into the next versions.

## New in 1.3.0

- ★ **New models:** Ideogram 4.6, Z-Image Turbo and Ideogram 4.
- ★ **macOS support (beta).**
- ★ **Fill without a prompt** (Qwen Image 2.1, Flux 3 Klein and Ideogram 4.6): leave the prompt empty and the selection blends into its surroundings, for example to cover a stain.
- ★ **Layout to Image:** draw boxes where objects, people and texts go, describe each, and generate (Ideogram 4.6, Ideogram 4, MOSS Image and Flux 3). The box editor is modelled on the one in [ComfyUI-KJNodes](https://github.com/kijai/ComfyUI-KJNodes) by kijai.
- ★ **Cut out:** four models to cut an object free, among them RMBG-3.0 for soft masks even behind hair, glass and smoke, and SAM 3 to select an object by clicking it; as a selection or a new layer with a mask.
- **Fill with a reference image:** put one image into it and write what to place, e.g. "place the cup from image 2 on the table" (Qwen, Flux 2, Flux 3, Ideogram 4.6).
- **Choose your variant:** Fill and Remove make three variants; a small window shows them all, one click puts that one in PhotoCraft (or switch back to the previous behaviour in the settings).
- **Your models:** your own SD 1.5, SDXL and other model files from ComfyUI; PxC recognises them and assigns a fitting preset, each with its own settings and LoRAs.
- **LoRA trigger words:** with the LoRA Manager (by willmiao), one click puts a LoRA's trigger words into the prompt.
- **Higher resolution:** pictures can be generated at up to 8 MP (more than 4 MP is experimental and depends on your GPU/VRAM).
- **Settings saved with the picture:** Saved T2I and Layout to Image generations save their settings as metadata. Drop one on PxC to load its prompt or all its settings again.
- **Faster and more reliable:** many optimisations and bug fixes.

## New in 1.2.0

- **Portable Windows version:** unzip and start, no Python, no setup.
- **Pick object:** click a thing in your picture and it becomes the selection (SAM 3).
- **Image to image:** a Denoise slider in Text to Image, for every model.
- **Custom LoRAs per model:** each model keeps and remembers its own list.
- **PhotoCraft 0.24** works, and git installs update with one button.
- **Shortcuts:** A opens the Advanced settings, Ctrl+C copies the canvas.

<!-- examples:start -->
<a id="examples"></a>

## Examples

All pictures in this table are made with **Ideogram 4.6**. (Github/Browsers zoom in, so the actual pictures are sharp.)

<table>
<tr>
<td width="50%" valign="top"><b>Layout to Image</b><br><a href="readme-images/examples/layout-to-image-window.png"><img src="readme-images/examples/layout-to-image-window.png" width="100%"></a><br><small>Three boxes in the Layout window of PxC</small></td>
<td width="50%" valign="top"><a href="readme-images/examples/layout-to-image-1.jpg"><img src="readme-images/examples/layout-to-image-1.jpg" width="100%"></a><br><small>Ideogram 4.6 · “a photograph of a medieval landscape with mountains and green pastures, medieval castle and a small town around it.” · Drop the picture on PxC to load its settings and boxes.</small></td>
</tr>
<tr>
<td width="50%" valign="top"><b>Layout to Image</b><br><a href="readme-images/examples/layout-to-image-2-window.png"><img src="readme-images/examples/layout-to-image-2-window.png" width="100%"></a><br><small>Two boxes, “man” and “crane”, in the Layout window of PxC</small></td>
<td width="50%" valign="top"><a href="readme-images/examples/layout-to-image-2.jpg"><img src="readme-images/examples/layout-to-image-2.jpg" width="100%"></a><br><small>Ideogram 4.6 · “a man is working at a construction site” · Drop the picture on PxC to load its settings and boxes.</small></td>
</tr>
<tr>
<td width="50%" valign="top"><b>Text to Image</b><br><a href="readme-images/examples/text-to-image-ideogram46-1.jpg"><img src="readme-images/examples/text-to-image-ideogram46-1.jpg" width="100%"></a><br><small>Ideogram 4.6 · “A vintage travel poster of a lighthouse on a rocky coast at sunset, big title "VISIT NORDKAP"” · with “Enhance my Prompt with LLM” on</small></td>
<td width="50%" valign="top"><b>Fill Selection without a prompt</b><br><a href="readme-images/examples/fill-empty-1-before.jpg"><img src="readme-images/examples/fill-empty-1-before.jpg" width="49%"></a> <a href="readme-images/examples/fill-empty-1-after.jpg"><img src="readme-images/examples/fill-empty-1-after.jpg" width="49%"></a><br><small>Ideogram 4.6 · before and after · the prompt left empty: the people in the selection are gone, the crossing goes on</small></td>
</tr>
</table>

<a href="EXAMPLES.md"><img src="readme-images/all-examples.svg" alt="All examples"></a>
<!-- examples:end -->

## New features

<table>
<tr>
<td width="50%" valign="top"><b>Choose a variant</b><br><a href="readme-images/new-features/choose-variant.jpg"><img src="readme-images/new-features/choose-variant.jpg" width="100%"></a><br><small>Fill and Remove make three versions; click one to see it in PhotoCraft, Apply keeps it.</small></td>
<td width="50%" valign="top"><b>Cut out</b><br><a href="readme-images/new-features/cut-out.jpg"><img src="readme-images/new-features/cut-out.jpg" width="100%"></a><br><small>SAM 3 selects what you click (it turns blue); Use as selection hands it to Fill or Remove.</small></td>
</tr>
<tr>
<td width="50%" valign="top"><b>New models</b><br><a href="readme-images/new-features/all-models.png"><img src="readme-images/new-features/all-models.png" width="100%"></a><br><small>Ideogram 4.6, Ideogram 4 and Z-Image Turbo join the list, and Your models brings your own files.</small></td>
<td width="50%" valign="top"></td>
</tr>
</table>

All new features: [New in 1.3.0](#new-in-130).

## Features

- **Ten SOTA models:** the newly released Ideogram 4.6, Qwen Image 2.1, Krea 2 Turbo, MOSS Image, MiniMax H3 Image, Flux 3 Klein, Flux 2 Klein, Fibo 2.0 Edit Turbo, Z-Image Turbo and Ideogram 4, plus your own model files. Local only: of course the models run in ComfyUI on your GPU.
- **Eight generation modes:**
  - <img src="readme-images/icons/text-to-image.png" alt="" width="20" height="20">&nbsp; Text to Image
  - <img src="readme-images/icons/layout.png" alt="" width="20" height="20">&nbsp; Layout to Image: draw boxes where things go
  - <img src="readme-images/icons/expand.png" alt="" width="20" height="20">&nbsp; Expand Image
  - <img src="readme-images/icons/fill.png" alt="" width="20" height="20">&nbsp; Fill Selection, also with a reference image, or to fill like Photoshop's Generative Fill
  - <img src="readme-images/icons/remove.png" alt="" width="20" height="20">&nbsp; Remove Selection
  - <img src="readme-images/icons/edit.png" alt="" width="20" height="20">&nbsp; Edit, with five modes in a list: Edit image · Multi image edit · Sketch to image · Scribble on photo · Scribble with reference
  - <img src="readme-images/icons/refine.png" alt="" width="20" height="20">&nbsp; Refine Image
  - <img src="readme-images/icons/upscale.png" alt="" width="20" height="20">&nbsp; Upscale

  Not every model offers every function or mode: Krea, for example, only does Text to Image. Every function and model starts with its tested settings; change them under Advanced settings if you like.
- **LLMs included:** tick “Enhance my Prompt with LLM” in Text to Image, Fill Selection, Edit image or Multi image edit, and a text model rewrites your prompt in detail; for edits it looks at the canvas and reference images first, and **Reroll prompt** has it write a new one. In Sketch to image, Scribble on photo and Scribble with reference it reads your drawing and writes the full prompt itself, so you only draw. In Remove Selection it names what to remove when you leave the prompt empty.
- **Your own prompts:** save any prompt under a name; it waits in Prompt Templates ▸ Custom prompts and brings back the function and model you made it with.
- **Model files made easy:**
  - **Download missing files** gets each model as one pack, every file in the right ComfyUI folder.
  - Already have a model? Pick your own file in the gear window ▸ Model Links: bf16, fp8, nvfp4, or GGUF with [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF).
  - Seven other versions (Qwen Image 2.1 Turbo, MOSS Image Base, Kromoss, Fibo 2.0 Dev, Krea 2 Turbo fp8, MiniMax H3 w4a8, Z-Image Base) are recognised and run with their model-card settings.

Window too small or too big? Gear <img src="readme-images/icons/gear.png" alt="gear" width="20" height="20"> window ▸ **Other settings** ▸ **Interface scale**.

<a id="more-features"></a>
<details>
<summary><h3>More features</h3></summary>

**Results**
- **Variants:** several results as layers in one group; Fill and Remove instead show three versions in a small window beside PxC, where you pick one. A **live preview** shows the picture while it is made.
- <img src="readme-images/icons/undo.png" alt="" width="20" height="20">&nbsp;<img src="readme-images/icons/redo.png" alt="" width="20" height="20">&nbsp;**Undo / Redo** in the header take back or bring back the last AI result.
- <img src="readme-images/icons/history.png" alt="" width="20" height="20">&nbsp;**History** (⋯ menu, bottom right) brings back earlier settings.
- **Clean VRAM** (⋯ menu) unloads every model from the GPU memory in ComfyUI.

**Prompts**
- **JSON / BBox prompt editor:** draw and describe regions for MOSS Image. With Ideogram 4.6, the same editor converts boxes to its native 0–1000 structured caption for Text to Image, or its native instruction-caption format for Edit; Magic Prompt is bypassed only for these structured prompts.
- <img src="readme-images/icons/palette.png" alt="" width="20" height="20">&nbsp;**Prompt Templates** add a ready-made style (examples below).
- <img src="readme-images/icons/describe.png" alt="" width="20" height="20">&nbsp;**Describe Canvas:** an LLM describes your picture, so you can reuse the description as a prompt for Text to Image.

**Selection, reference pictures and cut-out**
- <img src="readme-images/icons/cut.png" alt="" width="20" height="20">&nbsp;**Cut out** (scissors, bottom right): one window with four tabs. **BiRefNet** and **RMBG-2.0** cut out the main object (press Compute), **SAM 3** selects what you click or name, **RMBG-3.0** draws a soft mask also for glass, hair and smoke (optionally with a note what the object is made of). With a selection, only the rectangle around it is used (lasso or rectangle). **Create layer with mask** adds a copy of the picture with the mask as a new layer; **Use as selection** makes it the selection, ready for Fill or Remove. Needs the optional files under [Model downloads](#model-downloads).

- Drop, paste (Ctrl+V) or add pictures to the **reference slots**; name a slot in the prompt with **@** or a click on its tag. The scissors on a slot cut out its background with BiRefNet.

**Queue, batch and team use**
- While a run is on, Generate becomes **Add to queue** (Text to Image, Edit image, Refine Image, Upscale).
- <img src="readme-images/icons/batch.png" alt="" width="20" height="20">&nbsp;**Batch** runs Refine Image, Upscale or Edit image on all open pictures or a whole folder.
- <img src="readme-images/icons/queue.png" alt="" width="20" height="20">&nbsp;The **queue** window (Q, or the list symbol at the bottom right) shows every waiting and running job with its progress.
- **Team use:** run ComfyUI on one strong PC or server and point several PxC installations at it (gear window ▸ Other settings ▸ ComfyUI address). The queue lists your own jobs and, read-only, the jobs of the others, and the progress bar shows how many jobs are ahead of yours.

**Settings and files**
- **Save settings** / **Load defaults** at the bottom of Advanced settings; a blue dot marks a changed value.
- **Custom LoRAs** (their own fold-out above Advanced settings ▸ Add): each model keeps its own list, so switching models no longer means switching LoRAs by hand.
- **Trigger words** (optional): with [ComfyUI-Lora-Manager](https://github.com/willmiao/ComfyUI-Lora-Manager) installed in ComfyUI, a tag icon in a custom LoRA's row lists its trigger words (a word, several or a whole sentence); a click adds one to the prompt. Other settings ▸ LoRA Manager can add them by itself when you pick a LoRA. Without it everything works as before.
- **Hide this model** for models you do not use; **Check files** (Model Links ▸ ⋯) finds damaged downloads.

The shortcuts work only while the PxC window is active: click into it first.

| Shortcut | Does |
|---|---|
| Ctrl+Enter | Generate |
| Ctrl+Alt+Enter | Stop the run |
| Ctrl+Shift+S | Save image |
| Ctrl+C | Copy canvas (in a text field it copies the text) |
| Q | Open the queue |
| L | Open the Layout window (while Layout to Image is the function) |
| A | Open or close the Advanced settings |
| C | Open the Cut out window |
| Esc | Close the queue or the settings |

</details>

> Unofficial community project, not affiliated with PhotoCraft, ArtCraft or Storyteller. PhotoCraft is in early alpha.

<a id="style-prompt-examples"></a>
<details>
<summary><h2>Style prompt examples</h2></summary>

The Prompt Templates button beside the prompt adds a ready-made style text.

Every picture below has the same prompt, *a tawny owl perched on a mossy branch, facing the viewer*, followed by the style text under it. These examples were made with Qwen Image 2.1; other models will give different results.

<table>
<tr>
<td width="25%" valign="top"><img src="readme-images/examples/style-realistic-photo.jpg" alt="Realistic photo" width="100%"><br><b>Realistic photo</b><br><sub>realistic photograph, natural light, real materials, fine detail, true-to-life colours, sharp focus</sub></td>
<td width="25%" valign="top"><img src="readme-images/examples/style-street-photo-rainy-and-muted.jpg" alt="Street photo, rainy and muted" width="100%"><br><b>Street photo, rainy and muted</b><br><sub>cinematic street photography, muted desaturated palette, wet asphalt reflections, overcast atmospheric lighting, vintage urban architecture, candid narrative realism, shallow depth of field, grainy film aesthetic</sub></td>
<td width="25%" valign="top"><img src="readme-images/examples/style-oil-painting-19th-century-realism.jpg" alt="Oil painting, 19th-century realism" width="100%"><br><b>Oil painting, 19th-century realism</b><br><sub>19th-century realist oil painting, visible impasto brushstrokes, earthy colour palette, chiaroscuro lighting, atmospheric depth, textured canvas</sub></td>
<td width="25%" valign="top"><img src="readme-images/examples/style-swirling-night-sky-painting.jpg" alt="Swirling night-sky painting" width="100%"><br><b>Swirling night-sky painting</b><br><sub>swirling impasto oil brushstrokes, post-impressionist, vibrant cobalt blue and gold, dynamic rhythmic movement, dreamlike luminous atmosphere</sub></td>
</tr>
<tr>
<td width="25%" valign="top"><img src="readme-images/examples/style-japanese-ink-wash.jpg" alt="Japanese ink wash" width="100%"><br><b>Japanese ink wash</b><br><sub>sumi-e, ink wash painting, monochrome minimalism, bleeding ink, translucent layers, stark silhouettes, negative space</sub></td>
<td width="25%" valign="top"><img src="readme-images/examples/style-90s-anime-vhs-grain.jpg" alt="90s anime, VHS grain" width="100%"><br><b>90s anime, VHS grain</b><br><sub>1990s anime style, hand-painted cel animation, vintage VHS film grain, cinematic retro anime, moody atmospheric colour palette</sub></td>
<td width="25%" valign="top"><img src="readme-images/examples/style-low-poly-game-look.jpg" alt="Low-poly game look" width="100%"><br><b>Low-poly game look</b><br><sub>low-poly 3D, flat-shaded triangular facets, stylized game look, golden hour light, soft depth of field, clean simple textures</sub></td>
<td width="25%" valign="top"><img src="readme-images/examples/style-flat-corporate-illustration.jpg" alt="Flat corporate illustration" width="100%"><br><b>Flat corporate illustration</b><br><sub>Corporate Memphis, flat vector illustration, exaggerated proportions, minimalist character design, vibrant color blocking, clean geometric shapes</sub></td>
</tr>
</table>

A few more of the built-in styles:

**Text to Image** (83 styles in 13 groups)

- **Photo:** Tilt-shift, miniature look · Golden hour travel photo · Drone shot from above · Night light trails, long exposure
- **Studio & product:** Studio portrait · Business headshot · Product photo, glass on white · Food photography
- **Film look:** Film look, warm dusk · Neon city night, bokeh · 1970s film, muted greens
- **Black & white:** Black and white, hard light and shadows · Double exposure, black and white
- **Painting:** Oil painting, 19th-century realism · Impressionist painting, sunny · Watercolor storybook · Japanese ink wash
- **Drawing & print:** Pencil gesture sketch · Etching, cross-hatched · Linocut print
- **Graphic & poster:** Mid-century travel poster · Risograph, blue and yellow · Clear-line comic · Vintage paper collage
- **Anime & comic:** Modern anime, clean lines · Anime, golden sky · Manga, bold ink · 1930s rubber-hose cartoon
- **3D & craft:** 3D clay render · Claymation, stop-motion · Low-poly game look · Voxel diorama, pastel
- **Pixel & glitch:** Pixel art · VHS glitch
- **Retro & vintage:** Technicolor, 1950s print · Synthwave, neon retro
- **Fantasy & sci-fi:** Dark fantasy, glowing neon · Cyberpunk neon, rain · Cosmic glow
- **Surreal:** Floating objects, blue sky · Surreal reflections, pastel

**Edit** (34 styles in 7 groups; a style that Text to Image has too carries the same name and look)

- **Photo:** Realistic photo · Studio portrait · Vintage black-and-white photo · Cyanotype blue print, glowing
- **Film look:** Film look, warm dusk · Film look, cool blue night
- **Painting:** Watercolor storybook · Oil painting, 19th-century realism · Impressionist painting, sunny · Japanese ink wash
- **Drawing & print:** Pencil gesture sketch · Linocut print · Etching, cross-hatched
- **Anime & comic:** Animated film · Modern anime, clean lines · Clear-line comic
- **Graphic & poster:** Flat vector, sunny · Mid-century travel poster · Risograph, blue and yellow
- **Retro & vintage:** Pixel art · Technicolor, 1950s print · Synthwave, neon retro

**Sketch to image** (38 styles in 8 groups): the same looks for your drawings, e.g. Realistic photo · Animated film · Watercolor storybook · Clear-line comic

</details>

## Before you start

You need:

- **Windows 10/11, Linux or macOS (beta)** with a GPU with at least 8 GB VRAM (only tested on NVIDIA).
- **[PhotoCraft](https://github.com/storytold/photocraft/releases) 0.23.1 or newer**: the image editor where you work.
- **[ComfyUI](https://github.com/comfyanonymous/ComfyUI#installing)**: runs the AI models; leave it running while you work. Flux 2, Ideogram 4, Layout to Image, Upscale with Flux 3 and the tiles option of Upscale with Fibo also need the add-on [ComfyUI-KJNodes](https://github.com/kijai/ComfyUI-KJNodes) ([ComfyUI Easy Install](https://github.com/Tavris1/ComfyUI-Easy-Install) recommended, it includes that).
- **[Python](https://www.python.org/downloads/windows/) 3.10 or newer**. No Python yet? On Windows the setup offers to install it for you, or take the portable ZIP, which brings its own.
- **About 12 to 20 GB of free disk space per model you want to use, Ideogram 4 about 29 GB, MiniMax about 38 GB (about 30 GB with its smaller variant)**.

On a Mac (beta) ComfyUI can also run on another computer in your network.

Then follow [Install on Windows](#install-on-windows), [Install on Linux](#install-on-linux) or [Install on macOS (beta)](#install-on-macos-beta).

## Install on Windows

There are three ways to get PxC. They differ in what you need and in how you [update](#update) later:

| Way | You need | Update later |
|---|---|---|
| **A. Portable ZIP** (easiest) | nothing else: it brings its own Python | copy the new portable ZIP over it |
| **B. ZIP and setup** | Python 3.10 or newer (the setup offers to install it) | copy the new ZIP over it |
| **C. git and setup** (best for updates) | Python 3.10 or newer and [Git](https://git-scm.com/downloads/win) | one button: **Update now** |

1. **Get PxC**, one of:
   - **A. Portable:** download `pxc-<version>-windows-portable.zip` from the newest release on the **Releases** page of this repository (right side of the page) and unpack it to a folder you keep. Skip step 2. Settings stay in the folder `data` beside it, so you can move or copy the whole folder. The ZIP is not signed, so Windows SmartScreen may ask once (More info ▸ Run anyway).
   - **B. ZIP:** click **Code ▸ Download ZIP** (green button at the top of this page) and unpack it to a folder you keep, for example `C:\programs\pxc`.
   - **C. git:** open a terminal in the folder where PxC should go and run `git clone https://github.com/phil-haderer/pxc.git`.
2. **Set up** (only B and C): double-click **`setup-windows.bat`** in the PxC folder. It sets everything up and puts **PxC** on your desktop; it finds `photocraft.exe` itself and asks once if it can't. No Python yet? It offers to install Python 3.13 with one key press. Otherwise it opens the download page: install Python 3.13 with the default options, then run `setup-windows.bat` again.
3. **Start**: start ComfyUI, close PhotoCraft if it is open, then double-click **PxC** on your desktop (portable: **`Start PxC.bat`** in the folder `PxC`). PhotoCraft opens and the PxC window appears next to it. The portable version finds PhotoCraft by itself; if not: `Start PxC.bat --photocraft "C:\path\to\photocraft.exe"`.

   **Tip:** add `--use-ck-attention` at the end of the `main.py` line in your ComfyUI start file (`.bat`). The prompt writers (**Enhance my Prompt with LLM**) then run 2 to 5 times faster, with the same quality, and Qwen Image pictures about 25 % faster. Nothing to install: ComfyUI brings it along, you only add the flag. If ComfyUI then does not start, update ComfyUI or remove the flag again.
4. **Get a model**: in the PxC window click the gear <img src="readme-images/icons/gear.png" alt="gear" width="20" height="20"> ▸ pick a model ▸ **Download missing files**, then restart ComfyUI (it reads its model folders only when it starts). **Starter pack we recommend:** **Qwen Image 2.1** for editing (Fill, Remove, Expand, Edit, Upscale) and **MOSS Image** for Text to Image, about 30 GB together. **Flux 3 Klein** and **Ideogram 4.6** need a free Hugging Face account once (the button opens the page; log in and accept the licence there). You can also download the files by hand: see [Model downloads](#model-downloads).
5. **Generate**: pick a function and a model, type a prompt and press **Generate** (Ctrl+Enter). The status line at the bottom tells you what is happening.

## Install on Linux

1. **System packages** (Python 3.10+ with tkinter and venv):

   ```bash
   # Debian/Ubuntu
   sudo apt install python3 python3-tk python3-venv
   # Fedora
   sudo dnf install python3 python3-tkinter
   # Arch
   sudo pacman -S python tk
   # optional, to paste pictures from the clipboard: wl-clipboard (Wayland) or xclip (X11)
   sudo apt install wl-clipboard xclip
   # only if setup-linux.sh says libXcursor is missing (needed to drag pictures onto the reference slots)
   sudo apt install libxcursor1      # Fedora: libXcursor, Arch: libxcursor
   ```

2. **Get PxC**: best with git, so you can update later with one button (**Update now**): `git clone https://github.com/phil-haderer/pxc.git`. Without git: click **Code ▸ Download ZIP** (green button at the top of this page) and unpack it.
3. **Set up**: open a terminal in the PxC folder and run `./setup-linux.sh`. It makes a private Python environment, installs the packages and adds **PxC** to your application menu. It never installs system packages itself; if something is missing it prints the command for your distribution. (`./setup-linux.sh --check` only looks and changes nothing.)
4. **Start**: start ComfyUI, close PhotoCraft if it is open, then start **PxC** from the menu (or run `./pxc.sh`). PhotoCraft is found in `PATH`, `/opt`, your home folder, `~/Applications`, `~/AppImages`, `~/.local/bin`, as an AppImage or as a Flatpak. If it is somewhere else, PxC asks for it once (the binary or the AppImage) and remembers it. An AppImage must be executable (`chmod +x`).

   **Tip:** start ComfyUI with `python main.py --use-ck-attention`. The prompt writers then run up to 5 times faster, with the same quality. Nothing to install: ComfyUI brings it along, you only add the flag. If ComfyUI then does not start, update ComfyUI or remove the flag again.
5. **Get a model and generate**: as in steps 4 and 5 of [Install on Windows](#install-on-windows).

## Install on macOS (beta)

macOS support is new and has been tested on few Macs so far: please tell us in the **Issues** of this repository what works and what does not (your Mac, macOS version and, for errors, the Terminal output).

1. **Python 3.13:** install it from [python.org](https://www.python.org/downloads/macos/) ("macOS 64-bit universal2"); it brings Tk.
2. **Get PxC:** download `pxc-<version>-macos.zip` from the newest release on the **Releases** page of this repository and double-click it; you get a folder `pxc`. Move it where you want to keep it. With git instead (then **Update now** works later): `git clone https://github.com/phil-haderer/pxc.git`.
3. **Set up:** open Terminal, type `cd ` (with a space), drag the `pxc` folder into the window, press Return, then run `./setup-mac.sh`. It makes a private Python environment, installs the packages and looks for PhotoCraft.app. (`./setup-mac.sh --check` only looks and changes nothing.)
4. **Start:** start ComfyUI, close PhotoCraft if it is open, then double-click **`PxC.command`** in the folder (the first time: right-click ▸ Open ▸ Open, because macOS asks). PhotoCraft opens and the PxC window appears next to it. If PhotoCraft is not found: `PHOTOCRAFT=/path/to/PhotoCraft.app ./PxC.command`.
5. **ComfyUI on another computer:** start it there with `--listen`, then enter its address in gear <img src="readme-images/icons/gear.png" alt="gear" width="20" height="20"> ▸ **Other settings** ▸ **ComfyUI address**, e.g. `http://192.168.0.10:8188`; a green tick means it works.
6. **Get a model and generate**: as in steps 4 and 5 of [Install on Windows](#install-on-windows) (download the models on the computer that runs ComfyUI).

## Update

- Once a day at the start PxC asks GitHub for a newer version (GitHub sees your IP address and the PxC version, nothing else). Untick **Check for updates** in gear <img src="readme-images/icons/gear.png" alt="gear" width="20" height="20"> ▸ **Other settings** to stop it; **Check now** asks at once.
- A newer version shows as a blue dot on the gear <img src="readme-images/icons/gear.png" alt="gear" width="20" height="20">, with **Open release page** and **Skip this version** at the top of **Other settings**.
- To install it, by the way you installed PxC:
  - **git:** press **Update now** there, then restart PxC.
  - **ZIP:** download **Source code (zip)** on the release page and copy what is in its folder `pxc-<version>` over your PxC folder (replace the files), then restart PxC. Unpacking the ZIP into your folder only adds a new folder and keeps the old version.
  - **Portable:** download the new portable ZIP and copy what is in its folder `PxC` over your PxC folder, then restart PxC.
  - **macOS ZIP:** download the new `pxc-<version>-macos.zip` and copy what is in its folder `pxc` over your PxC folder, then restart PxC.
- Your settings in `data\` (Linux: `~/.config/pccomfy/`) stay as they are. Run the setup script again only if PxC or the release notes say so.

## Model downloads

**Starter pack:** we recommend **Qwen Image 2.1** for editing and **MOSS Image** for Text to Image; the lists below are sorted alphabetically. **You do not have to sort anything yourself.** Each model is one pack: the **Download missing files** button (gear window ▸ the model) downloads all missing files of that model and puts each one into the right ComfyUI folder automatically, sub-folders included; then restart ComfyUI. The list below is the same pack for downloading by hand: put each file into the folder named below it, inside your ComfyUI folder, then restart ComfyUI. You only need the files of the models you want. "Optional" files switch extra features on; without them the model still works.

<!-- model-downloads:start -->

<details>
<summary><b>Fibo 2.0</b>: about 13.7 GB needed</summary>

| File and its ComfyUI folder | Needed for | Size | Download |
|---|---|---|---|
| `fibo2_edit_turbo_int8_convrot.safetensors`<br>`models/diffusion_models` | all functions | 8.4 GB | [Hugging Face: Comfy-Org/Fibo-2.0](https://huggingface.co/Comfy-Org/Fibo-2.0/resolve/main/diffusion_models/fibo2_edit_turbo_int8_convrot.safetensors) |
| `qwen3vl_4b_int8_convrot.safetensors`<br>`models/text_encoders` | all functions | 4.9 GB | [Hugging Face: Comfy-Org/Krea-2](https://huggingface.co/Comfy-Org/Krea-2/resolve/main/text_encoders/qwen3vl_4b_int8_convrot.safetensors) |
| `flux2-vae.safetensors`<br>`models/vae` | all functions | 336 MB | [Hugging Face: Comfy-Org/Flux-2-Dev](https://huggingface.co/Comfy-Org/Flux-2-Dev/resolve/main/split_files/vae/flux2-vae.safetensors) |
| `4x-UltraSharpV2.safetensors`<br>`models/upscale_models` | Upscale | 140 MB | [Hugging Face: Kim2091/UltraSharpV2](https://huggingface.co/Kim2091/UltraSharpV2/resolve/main/4x-UltraSharpV2.safetensors) |

Optional (the model works without them, the named feature is greyed out):

| File and its ComfyUI folder | Feature | Size | Download |
|---|---|---|---|
| `taef2_decoder.pth`<br>`models/vae_approx` | live preview | 3 MB | [GitHub: madebyollin/taesd](https://raw.githubusercontent.com/madebyollin/taesd/main/taef2_decoder.pth) |

**Custom node:** The tiles option of Upscale also needs the custom node pack [ComfyUI-KJNodes](https://github.com/kijai/ComfyUI-KJNodes) (Color Match). Install it from the ComfyUI Manager or the link, then restart ComfyUI.

</details>

<details>
<summary><b>Flux 2 Klein</b>: about 18.6 GB needed</summary>

| File and its ComfyUI folder | Needed for | Size | Download |
|---|---|---|---|
| `flux-2-klein-9b_int8_convrot.safetensors`<br>`models/diffusion_models` | all functions | 9.4 GB | [Hugging Face: obsxrver/ComfyUI-Native-INT8_ConvRot](https://huggingface.co/obsxrver/ComfyUI-Native-INT8_ConvRot/resolve/main/diffusion_models/flux-2-klein-9b_int8_convrot.safetensors) |
| `qwen_3_8b_fp8mixed.safetensors`<br>`models/text_encoders` | all functions | 8.7 GB | [Hugging Face: Comfy-Org/Flux-2-Klein-9B](https://huggingface.co/Comfy-Org/Flux-2-Klein-9B/resolve/main/split_files/text_encoders/qwen_3_8b_fp8mixed.safetensors) |
| `flux2-vae.safetensors`<br>`models/vae` | all functions | 336 MB | [Hugging Face: Comfy-Org/Flux-2-Dev](https://huggingface.co/Comfy-Org/Flux-2-Dev/resolve/main/split_files/vae/flux2-vae.safetensors) |
| `ultra_real_v4.safetensors`<br>`models/loras/Flux 2` | Upscale, Refine Image | 166 MB | [Civitai](https://civitai.com/api/download/models/2846977) (Civitai may ask you to log in) |

Optional (the model works without them, the named feature is greyed out):

| File and its ComfyUI folder | Feature | Size | Download |
|---|---|---|---|
| `qwen3vl_4b_int8_convrot.safetensors`<br>`models/text_encoders` | Enhance my Prompt with LLM, Describe Canvas, Describe Multi Image Slot, Sketch to image, Scribble on photo, Scribble with reference | 4.9 GB | [Hugging Face: Comfy-Org/Krea-2](https://huggingface.co/Comfy-Org/Krea-2/resolve/main/text_encoders/qwen3vl_4b_int8_convrot.safetensors) |
| `taef2_decoder.pth`<br>`models/vae_approx` | live preview | 3 MB | [GitHub: madebyollin/taesd](https://raw.githubusercontent.com/madebyollin/taesd/main/taef2_decoder.pth) |

**Custom node:** Upscale (always in tiles) also needs the custom node pack [ComfyUI-KJNodes](https://github.com/kijai/ComfyUI-KJNodes) (Color Match). Install it from the ComfyUI Manager or the link, then restart ComfyUI. Without it Flux 2 is locked.

</details>

<details>
<summary><b>Flux 3 Klein</b>: about 18.2 GB needed</summary>

| File and its ComfyUI folder | Needed for | Size | Download |
|---|---|---|---|
| `flux3-image-klein-int8-convrot.safetensors`<br>`models/diffusion_models` | all functions | 5.8 GB | [Hugging Face: black-forest-labs/flux-3-image-klein-comfy](https://huggingface.co/black-forest-labs/flux-3-image-klein-comfy/resolve/main/diffusion_models/flux3-image-klein-int8-convrot.safetensors) (needs a free Hugging Face login and acceptance of the licence) |
| `qwen3.5_9b_flux3_prompt_upsampler_w4a8.safetensors`<br>`models/text_encoders` | all functions | 6.7 GB | [Hugging Face: black-forest-labs/flux-3-image-klein-comfy](https://huggingface.co/black-forest-labs/flux-3-image-klein-comfy/resolve/main/text_encoders/qwen3.5_9b_flux3_prompt_upsampler_w4a8.safetensors) (needs a free Hugging Face login and acceptance of the licence) |
| `qwen3vl_4b_int8_convrot.safetensors`<br>`models/text_encoders` | all functions | 4.9 GB | [Hugging Face: Comfy-Org/Krea-2](https://huggingface.co/Comfy-Org/Krea-2/resolve/main/text_encoders/qwen3vl_4b_int8_convrot.safetensors) |
| `flux2-vae.safetensors`<br>`models/vae` | all functions | 336 MB | [Hugging Face: Comfy-Org/Flux-2-Dev](https://huggingface.co/Comfy-Org/Flux-2-Dev/resolve/main/split_files/vae/flux2-vae.safetensors) |
| `flux-3-image-klein-outpaint.safetensors`<br>`models/loras/Flux 3` | Expand Image | 161 MB | [Hugging Face: ausboss/FLUX-3-Image-Klein-Outpaint-LoRA](https://huggingface.co/ausboss/FLUX-3-Image-Klein-Outpaint-LoRA/resolve/main/flux-3-image-klein-outpaint.safetensors) |
| `flux-3-image-klein-restore.safetensors`<br>`models/loras/Flux 3` | Upscale, Refine Image | 161 MB | [Hugging Face: ausboss/FLUX-3-Image-Klein-Restore-LoRA](https://huggingface.co/ausboss/FLUX-3-Image-Klein-Restore-LoRA/resolve/main/flux-3-image-klein-restore.safetensors) |
| `4x-UltraSharpV2.safetensors`<br>`models/upscale_models` | Upscale | 140 MB | [Hugging Face: Kim2091/UltraSharpV2](https://huggingface.co/Kim2091/UltraSharpV2/resolve/main/4x-UltraSharpV2.safetensors) |

Optional (the model works without them, the named feature is greyed out):

| File and its ComfyUI folder | Feature | Size | Download |
|---|---|---|---|
| `seedvr2_3b_int8_convrot.safetensors`<br>`models/diffusion_models` | SeedVR2 pre-cleaning in Upscale | 3.5 GB | [Hugging Face: Comfy-Org/SeedVR2](https://huggingface.co/Comfy-Org/SeedVR2/resolve/main/diffusion_models/seedvr2_3b_int8_convrot.safetensors) |
| `seedvr2_ema_vae_fp16.safetensors`<br>`models/vae` | SeedVR2 pre-cleaning in Upscale | 501 MB | [Hugging Face: Comfy-Org/SeedVR2](https://huggingface.co/Comfy-Org/SeedVR2/resolve/main/vae/seedvr2_ema_vae_fp16.safetensors) |
| `taef2_decoder.pth`<br>`models/vae_approx` | live preview | 3 MB | [GitHub: madebyollin/taesd](https://raw.githubusercontent.com/madebyollin/taesd/main/taef2_decoder.pth) |

**Custom node:** Upscale also needs the custom node pack [ComfyUI-KJNodes](https://github.com/kijai/ComfyUI-KJNodes) (Color Match). Install it from the ComfyUI Manager or the link, then restart ComfyUI.

</details>

<details>
<summary><b>Ideogram 4</b>: about 28.9 GB needed</summary>

| File and its ComfyUI folder | Needed for | Size | Download |
|---|---|---|---|
| `ideogram4_int8_convrot.safetensors`<br>`models/diffusion_models` | all functions | 9.6 GB | [Hugging Face: Comfy-Org/Ideogram-4](https://huggingface.co/Comfy-Org/Ideogram-4/resolve/main/diffusion_models/ideogram4_int8_convrot.safetensors) |
| `ideogram4_unconditional_int8_convrot.safetensors`<br>`models/diffusion_models` | all functions | 9.6 GB | [Hugging Face: Comfy-Org/Ideogram-4](https://huggingface.co/Comfy-Org/Ideogram-4/resolve/main/diffusion_models/ideogram4_unconditional_int8_convrot.safetensors) |
| `qwen3vl_8b_int8_convrot.safetensors`<br>`models/text_encoders` | all functions | 9.4 GB | [Hugging Face: Comfy-Org/Qwen-Image-2.1](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3vl_8b_int8_convrot.safetensors) |
| `flux2-vae.safetensors`<br>`models/vae` | all functions | 336 MB | [Hugging Face: Comfy-Org/Flux-2-Dev](https://huggingface.co/Comfy-Org/Flux-2-Dev/resolve/main/split_files/vae/flux2-vae.safetensors) |

**Custom node:** Both functions also need a recent [ComfyUI-KJNodes](https://github.com/kijai/ComfyUI-KJNodes) (Ideogram 4 prompt builder) and ComfyUI 0.46 or newer. Update both from the ComfyUI Manager, then restart ComfyUI.

</details>

<details>
<summary><b>Ideogram 4.6</b>: about 20.1 GB needed</summary>

| File and its ComfyUI folder | Needed for | Size | Download |
|---|---|---|---|
| `ideogram_4.6_int8_convrot.safetensors`<br>`models/diffusion_models` | all functions | 9.6 GB | [Hugging Face: ideogram-ai/Ideogram-4.6-dev-Comfy](https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy/resolve/main/diffusion_models/ideogram_4.6_int8_convrot.safetensors) (needs a free Hugging Face login and acceptance of the licence) |
| `qwen3vl_8b_int8_convrot.safetensors`<br>`models/text_encoders` | all functions | 9.4 GB | [Hugging Face: Comfy-Org/Qwen-Image-2.1](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3vl_8b_int8_convrot.safetensors) |
| `flux2-vae.safetensors`<br>`models/vae` | all functions | 336 MB | [Hugging Face: Comfy-Org/Flux-2-Dev](https://huggingface.co/Comfy-Org/Flux-2-Dev/resolve/main/split_files/vae/flux2-vae.safetensors) |
| `qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors`<br>`models/loras` | Text to Image, Edit, Fill Selection, Multi image edit, Remove Selection, Expand Image | 840 MB | [Hugging Face: ideogram-ai/Ideogram-4.6-dev-Comfy](https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy/resolve/main/loras/qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors) (needs a free Hugging Face login and acceptance of the licence) |

**Custom node:** All functions need ComfyUI 0.48 or newer (Magic Prompt and Snapback nodes); Layout to Image also a recent [ComfyUI-KJNodes](https://github.com/kijai/ComfyUI-KJNodes) (Ideogram 4 prompt builder). Update both, then restart ComfyUI.

</details>

<details>
<summary><b>Krea 2 Turbo</b>: about 18.6 GB needed</summary>

| File and its ComfyUI folder | Needed for | Size | Download |
|---|---|---|---|
| `krea2_turbo_int8_convrot.safetensors`<br>`models/diffusion_models` | all functions | 13.5 GB | [Hugging Face: Comfy-Org/Krea-2](https://huggingface.co/Comfy-Org/Krea-2/resolve/main/diffusion_models/krea2_turbo_int8_convrot.safetensors) |
| `qwen3vl_4b_int8_convrot.safetensors`<br>`models/text_encoders` | all functions | 4.9 GB | [Hugging Face: Comfy-Org/Krea-2](https://huggingface.co/Comfy-Org/Krea-2/resolve/main/text_encoders/qwen3vl_4b_int8_convrot.safetensors) |
| `qwen_image_vae.safetensors`<br>`models/vae` | all functions | 254 MB | [Hugging Face: Comfy-Org/Krea-2](https://huggingface.co/Comfy-Org/Krea-2/resolve/main/vae/qwen_image_vae.safetensors) |

Optional (the model works without them, the named feature is greyed out):

| File and its ComfyUI folder | Feature | Size | Download |
|---|---|---|---|
| `lighttaew2_1.safetensors`<br>`models/vae_approx` | live preview | 45 MB | [Hugging Face: lightx2v/Autoencoders](https://huggingface.co/lightx2v/Autoencoders/resolve/main/lighttaew2_1.safetensors) |

</details>

<details>
<summary><b>MiniMax H3 Image</b>: about 37.8 GB needed (about 29.4 GB with the smaller variant)</summary>

| File and its ComfyUI folder | Needed for | Size | Download |
|---|---|---|---|
| `minimax_h3_image_pruned_int8_convrot.safetensors`<br>`models/diffusion_models` | all functions | 21.0 GB | [Hugging Face: Comfy-Org/MiniMax-H3-Image](https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors) |
| `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`<br>`models/text_encoders` | all functions | 15.7 GB | [Hugging Face: Comfy-Org/MiniMax-H3-Image](https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors) |
| `minimax_h3_image_vae_fp16.safetensors`<br>`models/vae` | all functions | 1.2 GB | [Hugging Face: Comfy-Org/MiniMax-H3-Image](https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/vae/minimax_h3_image_vae_fp16.safetensors) |

Smaller variant (less disk space and VRAM; in our test about as good and as fast). Take it instead of the file it names; when both are in the folder, PxC uses the larger one:

| File and its ComfyUI folder | Use | Size | Download |
|---|---|---|---|
| `minimax_h3_image_pruned_w4a8.safetensors`<br>`models/diffusion_models` | instead of `minimax_h3_image_pruned_int8_convrot.safetensors` | 12.5 GB | [Hugging Face: Comfy-Org/MiniMax-H3-Image](https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/diffusion_models/minimax_h3_image_pruned_w4a8.safetensors) |

Optional (the model works without them, the named feature is greyed out):

| File and its ComfyUI folder | Feature | Size | Download |
|---|---|---|---|
| `qwen3.5_9b_w4a8_gptq.safetensors`<br>`models/text_encoders` | Enhance my Prompt with LLM, Describe Canvas, Describe Multi Image Slot | 7.3 GB | [Hugging Face: Comfy-Org/MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image/resolve/main/text_encoders/qwen3.5_9b_w4a8_gptq.safetensors) |
| `minimax-h3-image-outpaint.safetensors`<br>`models/loras/MiniMax` | Expand Image | 155 MB | [Hugging Face: ausboss/MiniMax-H3-Image-Outpaint-LoRA](https://huggingface.co/ausboss/MiniMax-H3-Image-Outpaint-LoRA/resolve/main/minimax-h3-image-outpaint.safetensors) |

</details>

<details>
<summary><b>MOSS Image</b>: about 13.1 GB needed</summary>

| File and its ComfyUI folder | Needed for | Size | Download |
|---|---|---|---|
| `moss_image_sft_int8_convrot.safetensors`<br>`models/diffusion_models` | all functions | 5.4 GB | [Hugging Face: Comfy-Org/MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image/resolve/main/diffusion_models/moss_image_sft_int8_convrot.safetensors) |
| `qwen3.5_9b_w4a8_gptq.safetensors`<br>`models/text_encoders` | all functions | 7.3 GB | [Hugging Face: Comfy-Org/MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image/resolve/main/text_encoders/qwen3.5_9b_w4a8_gptq.safetensors) |
| `flux2-vae_small.safetensors`<br>`models/vae` | all functions | 250 MB | [Hugging Face: Comfy-Org/MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image/resolve/main/vae/flux2-vae_small.safetensors) |
| `lenovo_moss.safetensors`<br>`models/loras/Moss` | Text to Image | 65 MB | [Hugging Face: Danrisi/lenovo_moss](https://huggingface.co/Danrisi/lenovo_moss/resolve/main/lenovo_moss.safetensors) |

Optional (the model works without them, the named feature is greyed out):

| File and its ComfyUI folder | Feature | Size | Download |
|---|---|---|---|
| `lora_dmd2.safetensors`<br>`models/loras/Moss` | Turbo LoRA | 1.2 GB | [Hugging Face: lodestones/MOSS-Image-Base-8-steps-dmd](https://huggingface.co/lodestones/MOSS-Image-Base-8-steps-dmd/resolve/main/lora_dmd2.safetensors) |
| `taef2_decoder.pth`<br>`models/vae_approx` | live preview | 3 MB | [GitHub: madebyollin/taesd](https://raw.githubusercontent.com/madebyollin/taesd/main/taef2_decoder.pth) |

</details>

<details>
<summary><b>Qwen Image 2.1</b>: about 17.3 GB needed</summary>

| File and its ComfyUI folder | Needed for | Size | Download |
|---|---|---|---|
| `qwen_image_2.1_int8_convrot.safetensors`<br>`models/diffusion_models` | all functions | 7.3 GB | [Hugging Face: Comfy-Org/Qwen-Image-2.1](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/diffusion_models/qwen_image_2.1_int8_convrot.safetensors) |
| `qwen3vl_8b_int8_convrot.safetensors`<br>`models/text_encoders` | all functions | 9.4 GB | [Hugging Face: Comfy-Org/Qwen-Image-2.1](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3vl_8b_int8_convrot.safetensors) |
| `qwen_image_2.1_vae_bf16.safetensors`<br>`models/vae` | all functions | 676 MB | [Hugging Face: Comfy-Org/Qwen-Image-2.1](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/vae/qwen_image_2.1_vae_bf16.safetensors) |

Optional (the model works without them, the named feature is greyed out):

| File and its ComfyUI folder | Feature | Size | Download |
|---|---|---|---|
| `qwen3.5_9b_w4a8_gptq.safetensors`<br>`models/text_encoders` | Enhance my Prompt with LLM, Describe Canvas, Describe Multi Image Slot, Sketch to image, Scribble on photo, Scribble with reference | 7.3 GB | [Hugging Face: Comfy-Org/MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image/resolve/main/text_encoders/qwen3.5_9b_w4a8_gptq.safetensors) |
| `qwen_image_2.1_turbo_lora_avg_rank_178_bf16.safetensors`<br>`models/loras/qwen` | Turbo LoRA | 913 MB | [Hugging Face: Comfy-Org/Qwen-Image-2.1](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/loras/qwen_image_2.1_turbo_lora_avg_rank_178_bf16.safetensors) |
| `taeqi2_1_decoder.pth`<br>`models/vae_approx` | live preview | 15 MB | [GitHub: madebyollin/taesd](https://raw.githubusercontent.com/madebyollin/taesd/main/taeqi2_1_decoder.pth) |

</details>

<details>
<summary><b>Z-Image Turbo</b>: about 12.2 GB needed</summary>

| File and its ComfyUI folder | Needed for | Size | Download |
|---|---|---|---|
| `z_image_turbo_int8_convrot.safetensors`<br>`models/diffusion_models` | all functions | 6.2 GB | [Hugging Face: Comfy-Org/Z-Image-Turbo](https://huggingface.co/Comfy-Org/Z-Image-Turbo/resolve/main/split_files/diffusion_models/z_image_turbo_int8_convrot.safetensors) |
| `qwen_3_4b_fp8_mixed.safetensors`<br>`models/text_encoders` | all functions | 5.6 GB | [Hugging Face: Comfy-Org/Z-Image-Turbo](https://huggingface.co/Comfy-Org/Z-Image-Turbo/resolve/main/split_files/text_encoders/qwen_3_4b_fp8_mixed.safetensors) |
| `ae.safetensors`<br>`models/vae` | all functions | 335 MB | [Hugging Face: Comfy-Org/Z-Image-Turbo](https://huggingface.co/Comfy-Org/Z-Image-Turbo/resolve/main/split_files/vae/ae.safetensors) |

Other version (pick it in the settings under Model Links; PxC sets its own values):

| File and its ComfyUI folder | What it is | Size | Download |
|---|---|---|---|
| `z_image_int8_convrot.safetensors`<br>`models/diffusion_models` | Z-Image Base: 30 steps, slower, with a negative prompt (instead of `z_image_turbo_int8_convrot.safetensors`) | 6.2 GB | [Hugging Face: Comfy-Org/Z-Image](https://huggingface.co/Comfy-Org/Z-Image/resolve/main/split_files/diffusion_models/z_image_int8_convrot.safetensors) |

</details>

<details>
<summary><b>Cut out models</b> (Cut out window, optional)</summary>

| File and its ComfyUI folder | Feature | Size | Download |
|---|---|---|---|
| `birefnet.safetensors`<br>`models/background_removal` | Cut out (BiRefNet) | 444 MB | [Hugging Face: Comfy-Org/BiRefNet](https://huggingface.co/Comfy-Org/BiRefNet/resolve/main/background_removal/birefnet.safetensors) |
| `rmbg-2.0.safetensors`<br>`models/background_removal` | Cut out (RMBG-2.0) | 885 MB | [Hugging Face: chflame163/ComfyUI_LayerStyle](https://huggingface.co/chflame163/ComfyUI_LayerStyle/resolve/main/ComfyUI/models/BiRefNet/RMBG-2.0/model.safetensors) |
| `rmbg3_int8_convrot.safetensors`<br>`models/diffusion_models` | Cut out (RMBG-3.0) | 8.4 GB | [Hugging Face: briaai/RMBG-3.0-Comfy](https://huggingface.co/briaai/RMBG-3.0-Comfy/resolve/main/diffusion_models/rmbg3_int8_convrot.safetensors) |
| `sam3.1_multiplex_fp16.safetensors`<br>`models/checkpoints` | Cut out (SAM 3, select by click) | 1.7 GB | [Hugging Face: Comfy-Org/sam3.1](https://huggingface.co/Comfy-Org/sam3.1/resolve/main/checkpoints/sam3.1_multiplex_fp16.safetensors) |

RMBG-2.0 is a community copy of the official file, which needs a Hugging Face login ([official page](https://huggingface.co/briaai/RMBG-2.0)).

RMBG-3.0 (the fourth tab, also for glass, hair and smoke) needs ComfyUI 0.46 or newer; its text encoder and VAE are the Fibo files. Licence CC BY-NC 4.0 (non-commercial).

SAM 3 (select a thing by clicking it) needs a recent ComfyUI with the SAM 3 nodes (tested with 0.43 to 0.46).

</details>

<!-- model-downloads:end -->

## Functions at a glance

You pick a **function** at the top, type a prompt and press **Generate**. PxC sends the picture (or the selection)
to ComfyUI and puts the result back into PhotoCraft as a new layer in a group, with a soft layer mask where that makes sense.

| Function | What it does |
|---|---|
| <img src="readme-images/icons/text-to-image.png" alt="" width="20" height="20">&nbsp;**Text to Image** | A new picture from text only, as a new layer.<ul><li>With **Denoise** below 1.0 it starts from the picture open in PhotoCraft and keeps more of it the lower you go (image to image).</li></ul> |
| <img src="readme-images/icons/layout.png" alt="" width="20" height="20">&nbsp;**Layout to Image** | <ul><li>Press **Draw layout** (or L) and draw boxes where objects, people and texts go; describe each box.</li><li>The prompt field describes the whole scene and its style.</li><li>Ideogram 4.6, Ideogram 4, MOSS Image and Flux 3.</li></ul> |
| <img src="readme-images/icons/expand.png" alt="" width="20" height="20">&nbsp;**Expand Image** | <ul><li>Extend the canvas with the Crop tool and fill the new area white.</li><li>PxC paints the new area.</li></ul> |
| <img src="readme-images/icons/fill.png" alt="" width="20" height="20">&nbsp;**Fill Selection** | Select an area and type what should appear there: Fill adds something new (to change what is there, use Edit image; to take it away, Remove Selection). Three ways to use it:<ul><li>**Without a prompt** (new and improved in 1.3.0; Ideogram 4.6, Qwen Image 2.1 and Flux 3): leave the prompt empty, and the selection is filled with something neutral that blends into its surroundings, for example to cover a stain, replace part of a landscape or also to remove an object.</li><li>**With a prompt:** describe what should appear in the selection.</li><li>**With a prompt and an image** (Qwen Image 2.1, Flux 2, Flux 3, Ideogram 4.6): put one reference image into the slot under the prompt and say what to do with it, e.g. "place the cup from image 2 on the table" (type @ to pick its name); the object lands inside your selection. With Flux 3 this is experimental.</li></ul>Fill with reference is now part of Fill Selection, and one reference image is allowed. |
| <img src="readme-images/icons/remove.png" alt="" width="20" height="20">&nbsp;**Remove Selection** | Draw a selection around any object, with a little margin, and name it in the prompt field ("car"). It is removed and the background is filled in.<br>**Tips:**<ul><li>Select the whole object with a little margin, its shadow included (a part outside the selection stays).</li><li>Name it in a word or two ("lamp", "dump truck").</li><li>Keep other objects out of the selection, what reaches into it often goes as well.</li><li>A rest is left? Run Remove again on the result.</li><li>Qwen Image 2.1 and Flux 2 Klein remove most reliably; Flux 3 Klein and Fibo sometimes leave part of the object.</li></ul> |
| <img src="readme-images/icons/edit.png" alt="" width="20" height="20">&nbsp;**Edit** › Edit image | <ul><li>Changes the whole picture based on your prompt.</li><li>Or use one of the many **Prompt Templates** (painting, comic, film look …).</li></ul> |
| <img src="readme-images/icons/edit.png" alt="" width="20" height="20">&nbsp;**Edit** › Multi image edit | <ul><li>Edits the picture with reference images (drop or paste images into the slots).</li><li>Can also be used to create new images from a blank canvas.</li><li>Type @ in the prompt to pick a reference image, or click the tag on a slot to put it where your cursor is.</li><li>This mode is highly experimental: the models often change more of the picture than you asked for, or get the size of an added object wrong. Use one reference image per edit for the best results.</li></ul> |
| <img src="readme-images/icons/edit.png" alt="" width="20" height="20">&nbsp;**Edit** › Sketch to image | <ul><li>Turns a sketch on a white canvas into a picture in the style you choose under **Prompt Templates** (photo, painting, comic …).</li><li>Simply replace `SUBJECT` in the prompt box with the subject.</li><li>Needs the model's prompt writer file (see [Model downloads](#model-downloads)). Fibo and MiniMax run it without one.</li></ul> |
| <img src="readme-images/icons/edit.png" alt="" width="20" height="20">&nbsp;**Edit** › Scribble on photo | <ul><li>Turns scribbles on a photo into real objects: scribble in bright red or green, or on a layer of its own; only that place changes.</li><li>Replace `SUBJECT` in the prompt with what goes there.</li></ul> |
| <img src="readme-images/icons/edit.png" alt="" width="20" height="20">&nbsp;**Edit** › Scribble with reference | <ul><li>Like Scribble on photo, but with a reference image: what it shows is placed where you scribbled.</li><li>Replace `SUBJECT` with what it shows ("a beagle dog").</li></ul> |
| <img src="readme-images/icons/refine.png" alt="" width="20" height="20">&nbsp;**Refine Image** | <ul><li>The picture is cleaned up at the same size, as a new layer.</li><li>Each model has one ready-made prompt for it in the prompt field.</li></ul> |
| <img src="readme-images/icons/upscale.png" alt="" width="20" height="20">&nbsp;**Upscale** | <ul><li>Pick a factor (1.5x to 4x) in the row "Upscale factor".</li><li>The whole picture is enlarged into a new document, up to 16 MP.</li></ul> |

<details>
<summary>Which model offers which function</summary>

| | Flux 3 | Flux 2 | Qwen Image 2.1 | Fibo | Krea 2 | MOSS | MiniMax | Z-Image | Ideogram 4 | Ideogram 4.6 | Your models |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Fill Selection | ✓ | ✓ | ✓ | ✓ | | | | | | ✓ | |
| Fill › with a reference image | ✓ | ✓ | ✓ | | | | | | | ✓ | |
| Remove Selection | ✓ | ✓ | ✓ | ✓ | | | | | | ✓ | |
| Expand Image | ✓ | ✓ | ✓ | ✓ | | | ✓ | | | ✓ | |
| Edit › Edit image | ✓ | ✓ | ✓ | ✓ | | | ✓ | | | ✓ | |
| Edit › Multi image edit (experimental) | ✓ | ✓ | ✓ | | | | ✓ | | | ✓ | |
| Upscale (new file) | ✓ | ✓ | ✓ | ✓ (up to 3x) | | | | | | | |
| Refine Image (same size) | ✓ | ✓ | ✓ | ✓ | | | ✓ | | | | |
| Edit › Sketch to image | ✓ | ✓ | ✓ | ✓ | | | ✓ | | | | |
| Edit › Scribble on photo | ✓ | ✓ | ✓ | ✓ | | | ✓ | | | | |
| Edit › Scribble with reference | ✓ | ✓ | ✓ | | | | | | | | |
| Text to Image | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Layout to Image (draw boxes) | ✓ | | | | | ✓ | | | ✓ | ✓ | |

</details>

<a id="help"></a>
<details>
<summary><h2>Help</h2></summary>

| You see | What to do |
|---|---|
| The dot next to **ComfyUI** (bottom left) is red, or "ComfyUI not connected" | Start ComfyUI. If it runs on another address or port: gear ▸ **Other settings** ▸ **ComfyUI address**, then Refresh. |
| "PhotoCraft not found" when you start | Windows: run `.venv\Scripts\python.exe -m pccomfy shortcut --photocraft "C:\path\to\photocraft.exe"` in the PxC folder (type `powershell` into Explorer's address bar). Linux: run `.venv/bin/python -m pccomfy shortcut` and choose the `photocraft` binary or the AppImage, or start once with `PHOTOCRAFT=/path/to/photocraft ./pxc.sh`. |
| "PhotoCraft did not open the control port" | Another PhotoCraft is already running: close all of them and start through the shortcut or menu entry. Or another program uses port 7878. |
| "No control-channel token" or "rejected the token" | PhotoCraft was started without PxC's start options. Close it and start through the shortcut or menu entry. Flatpak: see [Manual install and known limitations](#manual-install-and-known-limitations). |
| "You need to download …" | Open the gear window and download the missing file, then restart ComfyUI (it reads its model folders only at start). |
| A Flux 3 or Ideogram 4.6 download is refused | Log in to Hugging Face and accept the licence on the model page first. |
| On Linux nothing appears | Run `./pxc.sh` in a terminal; the message tells you what is missing. |
| **Enhance my Prompt with LLM** is slow | Start ComfyUI with `--use-ck-attention` (at the end of the `main.py` line in your start file). The prompt writers then run 2 to 5 times faster, with the same quality. |

**Report a problem.** Open an issue on this repository's **Issues** page and tell us:
- what you did, what you expected and what happened (the status line at the bottom of the window is useful);
- the **report** of PxC: gear window ▸ **Other settings** ▸ **Copy report**, then paste it into the issue. It lists the PxC version, Python, your settings and what ComfyUI and PhotoCraft answered; it contains no prompts and no access tokens.

If we ask for more: the last lines of `data\exchange\runs.jsonl` (Linux: `~/.cache/pccomfy/exchange/runs.jsonl`) have one line per run, and `last-graph.json` in the same folder is the exact request sent to ComfyUI. Both can contain your prompts, so look through them before you post.

</details>

<a id="manual-install-and-known-limitations"></a>
<details>
<summary><h2>Manual install and known limitations</h2></summary>

**Windows, by hand** (what `setup-windows.bat` does):

```bat
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
:: desktop shortcut (optional)
.venv\Scripts\python.exe -m pccomfy shortcut --photocraft "C:\path\to\photocraft.exe"
:: start without the shortcut (ComfyUI running, PhotoCraft closed)
.venv\Scripts\python.exe pxc.pyw --photocraft "C:\path\to\photocraft.exe"
```

The shortcut starts PhotoCraft with a control channel for PxC (local only, protected by a token, file access limited to `data\exchange`) and then PxC, without a console window.

**Linux, by hand** (what `setup-linux.sh` does):

```bash
# create the venv with the system Python: a Python from uv or pyenv brings a Tk that does not draw the Inter font
/usr/bin/python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./pxc.sh
# menu entry (optional)
.venv/bin/python -m pccomfy shortcut --photocraft /path/to/photocraft
```

Settings and the PhotoCraft token live in `~/.config/pccomfy/`. A different ComfyUI address or port goes into `~/.config/pccomfy/config.toml` (see `config.example.toml`). `.venv/bin/python -m pccomfy scale` shows how PxC detected the display scale.

**PhotoCraft as a Flatpak.** It is found by itself; to name it: `PHOTOCRAFT=flatpak:ai.storyteller.photocraft ./pxc.sh`. The Flatpak sandbox sees only Pictures and Documents, so PxC opens `~/.config/pccomfy` and `~/.cache/pccomfy` for the Flatpak run; that lets PhotoCraft write its token file there.

**Model files.** All files with sizes, folders and links are listed under [Model downloads](#model-downloads). The gear window lists the same files with a download button; PxC enables a model when it finds all the files for its standard settings. To keep the memory use low, PxC uses int8 ConvRot files for most models; the exceptions are the text encoders of MiniMax (nvfp4) and Flux 2 (fp8mixed) and the prompt writers (w4a8). Some files are gated: log in to Hugging Face and accept the licence on the model page first. Flux 3 and Ideogram 4.6 are among them.

**Known limitations.**
- Tested with NVIDIA cards only. On Linux it was run on Linux Mint (X11 and Cinnamon Wayland); the setup scripts are also checked automatically on Ubuntu, Debian, Fedora and Arch, but daily use there is not tested yet.
- Linux: under X11 the window stays above PhotoCraft and minimises with it; under Wayland it is a normal window that stays on top.
- During a run, PhotoCraft briefly opens a temporary document. Please don't switch documents or change the selection while a run is going.
- A run consists of several PhotoCraft steps (history entries).
- CMYK, Lab and 16-bit documents go through 8-bit RGB.
- Denoise in Text to Image works differently per model: at the same value Qwen Image keeps much more of your picture than the other models.

</details>

## License

PxC's code is free to use under your choice of [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE). The AI models are not
included; each has its own licence on its model page.

## Credits

PxC started as a fork of [photocraft-comfyui-bridge](https://github.com/Peszemeszek/photocraft-comfyui-bridge) by Przemysław Kudaka (Peszemeszek), MIT or Apache-2.0. Parts of its code for the PhotoCraft and ComfyUI connection are still in PxC.

Also uses [ComfyUI](https://github.com/comfyanonymous/ComfyUI), the [Inter](https://rsms.me/inter/) font (SIL OFL 1.1), [Lucide](https://lucide.dev) icons (ISC), style texts from [Krea2-Style-Explorer](https://github.com/ThetaCursed/Krea2-Style-Explorer) by ThetaCursed (MIT) and name matching adapted from ComfyUI Model Linker by kianxyzw (MIT). The box editor of Layout to Image was inspired by the one in [ComfyUI-KJNodes](https://github.com/kijai/ComfyUI-KJNodes) by kijai.

Photos: Magnific, Freepik, Pexels, Unsplash
