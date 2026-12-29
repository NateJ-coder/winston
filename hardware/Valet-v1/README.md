# Winston Valet casing — v1 (16 Dec 2026)

Chosen design: the Valet. 74 × 74 × 132 mm black tower, white rear option, touch pad on top.
All holes follow PROVEN_SPECS.md (M3 clearance 3.4, drop-in nut 5.9, M2 clearance 2.4,
4×1.5 magnets in 4.7 × 1.5 pockets).

## Files

| File | What | Print |
| --- | --- | --- |
| `PLATE_A_small_parts.stl` | Lid, Pi sled, camera bracket, touch pad, clamp bar — already laid out and in print orientation | Print first, 0.2 mm, 3 walls, 15% infill. Pad in black if the lid is white, or paint it. |
| `valet_body.stl` | The tower, one piece, prints standing, no supports (cable opening is a self-supporting arch) | Black PLA, 0.2 mm, 3 walls, 10-15% infill. Tall print: slow outer walls a touch, use a brim. |
| `valet_lid.stl` | Top cap, exported upside down (correct print orientation) | Included in Plate A |
| `valet_touch_pad.stl` | Ø38 pad, spigot drops into the lid hole, glue | Included in Plate A |
| `valet_camera_bracket.stl` | Camera board bolts to it (M3 × 4 + nuts at 32 × 32), slides down the front rails | Included in Plate A |
| `valet_pi_sled.stl` | Pi 5 bolts on with M2 + nuts (58 × 49 grid), slides down the rear rails | Included in Plate A |
| `valet_sensor_clamp_bar.stl` | Presses the touch sensor against the pad from below, M3 into the lid boss nuts | Included in Plate A |
| `valet_rim_fit_coupon.stl` | Optional: top 16 mm of the body for testing lid fit and magnets without the big print | Only if a fit disappoints |

## Assembly

1. Bolt the camera board to the bracket (M3 + nuts), lens through the round window.
2. Bolt the Pi to the sled (M2 + nuts on the 3 mm standoff bosses).
3. Drop drop-in M3 nuts into the two lid boss tips; glue 4 magnets into the lid pockets
   and 4 into the body post pockets. Check polarity before gluing the second set.
4. Push the two INMP441 mics into the cradles behind the front wall, wires down.
5. Slide the camera bracket down the front rails until it hits the stops
   (lens ends up flush with the inner wall, 3.2 mm reveal).
6. Slide the Pi sled down the rear rails, Pi facing forward. Cables out the rear arch.
7. Touch sensor: pad glued into the lid from above, sensor flat against the pad spigot
   underneath, clamp bar over it into the boss nuts. Header pins face the open side.
8. Lid drops on, magnets hold it. Corners have no skirt — that is where the posts live.

## Tolerances to watch (no coupons printed)

- Lid skirt is 0.4 mm per side inside the body. If it rattles, tape shim; if tight, sand.
- Rail channels are 3.4 mm for 3 mm plates. Proven spec for sideways M3 but not for plates;
  first time this gap is used this way.
- Camera lens hole is Ø17.5 for the Ø15 barrel.

## BOM

- 8 × magnets 4 × 1.5 mm
- 4 × M3 bolts + nuts (camera), 2 × M3 bolts + 2 drop-in nuts (sensor clamp)
- 4 × M2 bolts + nuts (Pi)
- Glue for magnets and pad

Decision log: casing designer step is CUT from Welcome/personalise — Craige doesn't choose
a casing, he gets this one. Remove section 9 (casing) from `desk/Welcome UI/personalise.html`
and `casing.js` when next working the UI.

## Lid v2 — Fuzio logo touch insert (18 Dec 2026)
Replaces valet_lid.stl + valet_touch_pad.stl + valet_sensor_clamp_bar.stl.
- `valet_lid_v2_logo.stl` (black): 74x74x3 plate, Fuzio mark (40 mm tall, top of mark toward the back) cut right through.
  Front/back locating tabs only (side tabs fouled the rails). Magnet pockets unchanged. Two M3 bosses at x=±25.5, 7.4 mm long, hex nut pocket at the tip.
- `valet_logo_insert.stl` (white): logo prongs 4.8 mm tall on a 40x52x1.8 flange. Prongs push up through the lid from underneath and sit flush with the top; 0.2 mm clearance per side. The thin bottom of the loop was below printable width, so the loop is open there by design.
- `valet_sensor_clamp_bar_v2.stl` (black): 61x10x3 bar with a 30x8x0.6 pad. Stack from the lid down: flange 1.8 → touch module 2.4 → pad/bar. Bar is set for 0.4 mm squeeze, so no foam needed. Keep the module's pin header toward a free edge, away from the bar.
- Sensor pad side faces the flange. Capacitive touch works through the 1.8 mm flange + 0.2 mm gap.
- Source: `lid2.py` (cloud workspace), traced from `Fuzio/Brand Assets/Logo/Fuzio logo mark - transparent.png`.
- G-code: `PLATE_BLACK_lid_v2_bar_PLA_48m49s.gcode` (black, 16 g), `valet_logo_insert_WHITE_PLA_15m15s.gcode` (white, 5 g). SD card wasn't in, so they're in this folder — copy to D:.

### Two-tone version (chosen, 18 Dec 2026)
White lid + black insert with the crescent swoosh in white, like the real mark.
- Lid: same `valet_lid_v2_logo.stl`, printed WHITE → `D:\valet_lid_v2_logo_WHITE_PLA_41m57s.gcode`.
- `valet_logo_insert_v2_twotone.stl`: black swoosh prongs stop at 4.2 mm (0.6 below the lid top); the crescent runs to 4.8 (flush), inset 0.6 mm from the outline so a black rim always separates it from the white lid.
- `PLATE_BLACK_insert_v2_bar.stl` + clamp bar → `D:\PLATE_BLACK_insert_v2_bar_PAUSE_L22_swap_to_white_PLA_22m18s.gcode`.
  Start in BLACK. The print pauses at layer 22 (z 4.2 mm): swap to WHITE, purge until clean, resume. Only the crescent prints after the pause. The bar finishes before the pause.
- Source: `insert2.py` (crescent = orange pixels of the PNG). Superseded: `PLATE_BLACK_lid_v2_bar_*.gcode`, `valet_logo_insert_WHITE_*.gcode`.
- Update: Nate will paint the crescent instead of a filament swap. Print `D:\PLATE_BLACK_insert_v2_bar_onepiece_PLA_22m18s.gcode` in black, no pause (the `..._PAUSE_L22_...` file is superseded). The 0.6 mm step is kept as a paint edge.
- Final split (18 Dec, 15:50): print `D:\PLATE_lid_v2_and_bar_PLA_48m49s.gcode` (lid + clamp bar, one colour, white) and `D:\valet_logo_insert_v2_ALONE_PLA_15m9s.gcode` (insert on its own, black, crescent to be painted). All other lid-v2 G-codes on D: are superseded and can be deleted: valet_lid_v2_logo_WHITE_*, PLATE_BLACK_insert_v2_bar_onepiece_*, PLATE_BLACK_insert_v2_bar_PAUSE_L22_*.
