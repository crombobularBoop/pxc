# tags: start, settings
"""Ming Image is hidden for 1.3.0 (user 8.12. late, choice A): not in the model list, the gear window or the workflow list;
PCCOMFY_SHOW_HIDDEN=1 at the start shows it again. A saved state with Ming opens no Ming.
Run: python tests/test_release_hidden.py"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = ("from pccomfy import models as m; print(','.join(x.key for x in m.MODELS)); print(','.join(x.key for x in m.PICK_ORDER)); "
        "print(int('ming-image-t2i.json' in m.PARKED_WORKFLOWS)); print(m.model_for_workflow('ming-image-t2i.json') is m.MING); "
        "print(m.BY_KEY['ming'] is m.MING)")


def run(show):
    env = {k: v for k, v in os.environ.items() if k != "PCCOMFY_SHOW_HIDDEN"}
    if show:
        env["PCCOMFY_SHOW_HIDDEN"] = "1"
    out = subprocess.run([sys.executable, "-c", CODE], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
    return out.split()


hidden = run(False)
assert "ming" not in hidden[0].split(",") and "ming" not in hidden[1].split(","), hidden
assert hidden[0].split(",") == ["flux3", "flux2", "qwen", "fibo", "krea2", "moss", "minimax", "zimage", "ideogram", "ideogram46", "sdxl"], hidden
assert hidden[2:] == ["1", "False", "True"], hidden          # graph not offered, opens no tab, the code still knows Ming
shown = run(True)
assert "ming" in shown[0].split(",") and "ming" in shown[1].split(","), shown
assert shown[2:] == ["0", "True", "True"], shown

# the window: a saved state with Ming (model and graph) opens neither (gui.py, the start values)
src = (ROOT / "pccomfy" / "gui.py").read_text(encoding="utf-8")
assert 'BUILTIN if wf in models.PARKED_WORKFLOWS else wf' in src and 'key if shown or key not in models.BY_KEY else ""' in src
print("test_release_hidden: ok")
