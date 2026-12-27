# Winston desk assets

| File | In Git | Purpose |
| --- | --- | --- |
| `Winston_animated_v2.glb` | yes | Runtime model. `Today UI/winston.js` loads it; the UI needs nothing else from Blender. |
| `Winston_animated_v2.blend` | yes | Editable v2 scene (rig, IK-baked animations, props). Open it to tweak by hand and re-export. |
| `Winston_animated_clean.blend` | yes | Input to `rework_winston_v2.py`. The script never modifies it. |
| `rework_winston_v2.py` | yes | Rebuilds v2 from the clean file: writes `Winston_animated_v2.blend` and `Winston_animated_v2.glb`. |
| `cleanup_winston_animations.py` | yes | Historical step that produced the clean file from `Winston_animated.blend`. That input is not in Git. |
| `three/` | yes | three.js 0.169 (MIT) and its model loader, so 3D Winston needs no internet. |
| `winston-avatar.png`, `winsotn-reference.png` | yes | UI fallback avatar; design reference image. |
| `*.blend1`, older models/exports, `Videos/` | no | Kept on the original machine only (see `.gitignore`). |

## Supported Blender workflows (Blender 4.x/5.x with the bundled glTF exporter)

**Regenerate the runtime GLB from the committed input:**

```powershell
blender --background --python desk\assets\rework_winston_v2.py
```

Or open `Winston_animated_clean.blend`, then run the script from the Scripting tab. The assets folder comes from `WINSTON_ASSETS` if set, otherwise from the script's folder, otherwise from the folder of the open `.blend`. No machine path is hard-coded.

**Edit by hand:** open `Winston_animated_v2.blend`, change it, then export glTF Binary (`.glb`) over `Winston_animated_v2.glb` with animations, skins, morphs and NLA tracks enabled. Re-running `rework_winston_v2.py` overwrites manual edits in v2.

Regenerating the GLB has not been tested from a fresh clone. The committed GLB is what the UI uses.
