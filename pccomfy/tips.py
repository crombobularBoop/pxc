"""Tips of the day: the texts of the start-up popup (gui_tips.py). English, one tip per entry; edit the words between the quotes.
The order is the numbering of docs/tooltips-entwurf.md; the popup remembers the tips it showed by their text (gui_tips.tip_id), so tips may be removed or reordered. Check them against the code when functions change (PLAN.md point 16)."""

TIPS = (
    "Fill Selection adds something new: select an area and describe only what should appear there, e.g. \"add a red flower\". With Qwen and Flux 3 you can leave the prompt empty: the selection is filled with something neutral that blends into its surroundings. To change what is there, use Edit image. Always hide the layers of previous results before the next run.",     # W4 (user 7.12.)
    "Fill Selection with an empty prompt (Qwen and Flux 3): the selection blends into its surroundings, e.g. to cover a stain or a scratch.",
    "Remove Selection: keep the whole object inside the selection and name what to remove, e.g. \"car\".",
    "Remove Selection: if the first try doesn't work, run it a second time.",
    "Expand Image: crop outward with the Crop tool (Enter), fill the new area white, and try an empty prompt first. Expand big areas in small steps.",
    "In Multi Image Edit your PhotoCraft picture is the first image, slot 1 the second. Click the tag under a slot to put the right name into your prompt; each model counts its own way (Flux 3 starts at 0). Cut out the object in the reference image before using it.",
    "Drag a slot picture into the prompt box: its tag lands where you let go, and the text cursor shows the spot.",
    "The Describe icon on a slot picture writes a short description of it into your prompt, as its own line starting with the slot's tag (e.g. \"image 2: a red leather bag\"). Edit or delete it freely.",
    "Fill Selection with a reference image (Qwen, Flux 2, Flux 3): put one picture in the slot under the prompt and say what to do with it, e.g. \"place the cup from image 2 on the table\" (type @ to pick its name). The object lands inside your selection.",     # FR3 (7.12.), replaces Insert reference
    "Edit, tab Sketch to image: choose a style under Prompt Templates and replace SUBJECT in the prompt. Tab Scribble on photo: scribble in bright red or green, or on a layer of its own; only that place changes.",
    "Edge feather softens the seam, in % of the selection's shorter side. It shows up with the soft layer mask (Fill, Remove); 0 = hard edge.",
    "\"Show feather\" paints the blend area red in PhotoCraft (Quick Mask). Click it again, or Generate, to get your selection back.",
    "\"Save settings\" at the bottom of the Advanced settings keeps what you changed on this page as its start settings for this function and model; \"Load defaults\" next to it brings back the PxC standard settings and forgets yours.",
    "MOSS does Text to Image only; Krea 2 is the fast Text to Image model.",
    "The gear window lists the files each model needs. Click a file's field to use a file ComfyUI already has under another name.",
    "\"Live preview\" shows the picture while it is made. It is greyed out until the model's preview decoder file is downloaded.",
    "MOSS Text to Image is best without the DMD2 speed LoRA: it starts at 25 steps, CFG 3.0; 35 steps give the most detail. The LoRA (8 steps) is faster but looks more artificial.",
    "Ctrl+Enter generates. Ctrl+Alt+Enter cancels the run.",
    "History in the ⋯ menu at the bottom right lists your last 20 runs. Click one to load its settings with a new seed; nothing starts by itself.",
    "Describe Canvas (above the prompt) adds a short description of the picture in PhotoCraft to the start of your prompt. Ctrl+Z in the field undoes it.",
    "Upscale and Refine Image: the \"Mix Source/New\" slider blends the plain scaled original into the result; below 100 % it tames over-sharp results.",
    "Right-click a model chip and choose \"Hide this model\" to take it out of the window. It comes back with the tick in its tab of the gear window, or all at once with \"Show all hidden models\" (Other settings).",
    "Edit, tab Edit image: say what should change, e.g. \"Make the person smile.\"",
    "The Save button right of the prompt keeps the text of your prompt under a name. Find it under Prompt Templates > Custom prompts: Use replaces the prompt, Append adds it at the end.",
    "Text to Image: a style replaces a prompt you have not changed and goes as a new line under your own text. Right-click a style for Append or Replace; Ctrl+Z in the field takes it away again.",
    "The bin icon in the prompt field deletes the prompt. Ctrl+Z in the field brings it back.",
    "Upscale, Refine Image and Scribble on photo start with their default prompt; Sketch to image starts empty until you choose a style. Your own text waits aside and comes back with the next function that has none.",
    "MiniMax H3 Image is made for 6 steps at CFG 1. It needs a recent ComfyUI and plenty of system RAM, because it does not fit into 16 GB VRAM.",
    "MiniMax: put every text that should appear in the picture in quotes, e.g. a sign saying \"OPEN\". Check the letters; fix small mistakes with Edit.",
    "MiniMax: for more than three things, say how they are arranged, e.g. \"six cups in two rows of three\".",
    "MiniMax: tie each exclusion to an object, e.g. \"a table with no cloth on it\", not just \"no cloth\".",
    "MiniMax: describe what the light does to the subject, e.g. \"backlit, the face in shadow, a bright rim around the hair\".",
    "MiniMax: place things by the picture's edges, e.g. \"at the top left corner\", rather than by left and right alone.",
)
