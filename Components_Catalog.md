# ChocTurret: Components Catalog

The master list of parts available for the project. The design doc (`ChocTurret_Requirements_and_Design.md`) says *how* parts are used; this file is *what we have*.

**How to add a part:** add a row to the right table. Fill in what you know and leave the rest as `?`. Claude will pick up new rows and fold them into the design.

**Status key:** `on hand` · `to buy` · `optional` · `not used` (kept for reference)

---

## Compute & control

| Item | Qty | Key specs | Status | Planned use | Notes |
|---|---|---|---|---|---|
| Raspberry Pi 5 | 1 | | on hand | Main brain: vision, gesture, ballistics, Python backend + web UI | Runs standalone. Needs a 27 W USB-C supply (? on hand) |
| Raspberry Pi 3B | 1 | Cortex-A53 1.2 GHz, 1 GB (Peter thinks it's a 3B) | not used | — | Too slow for multi-person pose + web UI |
| Mac mini (M6) | 1 | | on hand | Development, calibration analysis | Not needed at runtime |
| ESP32 DevKit V1 | ? | 3.3 V logic | on hand | Real-time motor control + safety (proposed, D-004 undecided) | Other Arduino-type boards also available |

## Cameras & sensors

| Item | Qty | Key specs | Status | Planned use | Notes |
|---|---|---|---|---|---|
| Microsoft Kinect V1 | 1 | RGB + depth, 640×480 @ 30 fps, ~0.8–4 m | on hand | Primary sensor: people, pose, mouth 3D position | Own 12 V power adapter (on hand) |
| Logitech webcam: **Logi Webcam C920e** (reports itself so on macOS; earlier listed as C930) | 1 | USB, up to 1080p, ~78° diagonal field of view (the C930 would be ~90°) | on hand | Auxiliary / fused view in web UI | Mount in line above/below the Kinect RGB lens. Scripts find it by name ("logi"). **On macOS via OpenCV it only delivers frames at 640×480** (default and 1280×720: light on, no frames). Higher resolution would need a different capture route (TBC). **Note:** in 640×480 the camera crops its 16:9 sensor, so its view (~56° wide) is *narrower* than the Kinect's (~62°); the wide view (~70°) needs 1280×720+. Plan: check HD capture on the Pi (Linux/V4L2) first; Mac fallback = capture via AVFoundation directly |
| FC-51 IR proximity sensor | 1 | Reflective IR, digital out, trimmer range | on hand | Ball-present sensor in breech | Test on real Maltesers (dark chocolate) |
| PAT9125EL optical tracking sensor | 1 | Laser optical flow, I²C, max ~30 in/s (~0.76 m/s) | optional | Pan/tilt missed-step check, or feed jam detection | From a Prusa filament sensor |
| Micro switches | 2 | | on hand | Homing: pan + tilt | |

## Motors & drivers

| Item | Qty | Key specs | Status | Planned use | Notes |
|---|---|---|---|---|---|
| NEMA17 stepper | ? | | on hand | Pan + tilt (need 2) | |
| HP CB760-60030 DC motor | 2 | Ø24 × 30.8 mm, 12 V nominal, 2 mm shaft, knurled pinion, Mabuchi-made | on hand | Flywheel drive (one each) | No spare. Shaft/pinion/mounting details still to measure |
| HP CB605-60043 DC motor | 1 | HP ADF / scanner drive motor (LaserJet Enterprise M830 / M855 / M880). Smaller than the CB760s. **Worm on the output shaft**; **built-in encoder** (slotted disc + optical sensor) on the other end. Voltage: ? | optional | **Not a flywheel motor** (the worm is a big speed reduction). Good for slow, precise, position-controlled jobs: e.g. driving the **feed escapement** through a printed worm wheel (one ball per indexed turn, counted by the encoder), or a self-locking drive | **Worm: Ø5 mm outside, ~2 mm pitch** (measured). That's about module 0.64 if 2.0 mm is the axial pitch; it may really be module 0.6 (1.885 mm pitch) → confirm by measuring across 10 threads (≈18.9 mm for m0.6, 20.0 mm for exactly 2 mm). Still needed: number of starts, motor voltage, encoder wire count. Small teeth (~1.4 mm deep): printable on the K2 Plus, but a 0.2–0.25 mm nozzle would give a cleaner worm wheel |
| Other DC motors + controllers | ? | | on hand | — | Details TBC |
| Standard RC servo | ? | ~40 × 20 × 37 mm body | on hand | Pusher arm | Model TBC |
| 9 g micro servo | 1 | | on hand | Feed escapement | |
| TMC2209 stepper driver | ? | Up to ~29 V, UART | on hand | Pan + tilt steppers (need 2) | |
| L298N dual H-bridge module | several | ~2 V drop, ≤2 A/channel, heatsink fitted | on hand | Flywheel motors (1 module, 2 channels) | |

## Power

| Item | Qty | Key specs | Status | Planned use | Notes |
|---|---|---|---|---|---|
| 24 V power supply | 1 | 60 W (2.5 A) | on hand | Steppers; source for 5 V bucks | |
| 12 V power supply | ? | ? | on hand (TBC) | Spare / fallback | Mentioned as available; rating unknown |
| USB-C PD trigger board | 1 | Fixed output 5 / 9 / 12 / 15 / 20 V | on hand | Flywheel supply, **set to 15 V** | Check output with a multimeter first |
| Apple USB-C power adapter | 1 | ~96 W (Peter thinks): 5 / 9 / 15 V 3 A / 20 V, no 12 V | on hand | Feeds the PD trigger board | |
| HW-133A-F buck converter (MP1584EN) | 1 | 4.5–28 V in, 0.8–20 V out, 3 A peak / ~2 A cont. | on hand | 24 V → 5 V logic rail | Not for servos or flywheels. Add input cap, set 5.0 V before connecting |

## Mechanical hardware

| Item | Qty | Key specs | Status | Planned use | Notes |
|---|---|---|---|---|---|
| 608 skateboard bearings | ? | 8 × 22 × 7 mm | on hand | Flywheel axles, tilt stub, turntable rollers | Printed seat Ø22.1–22.2 mm (test print) |
| Brass rod | ? | 100 mm long; Ø 2, 2.5, 3, 4, 5, 6, 8 mm | on hand | 8 mm: axles. 5–6 mm: slide rails. 2–4 mm: pins | 8 mm fits the 608 bore |
| M3 cap-head screws | ? | Up to 40 mm long; head Ø5.2 × 3.0 mm | on hand | General fastening | Counterbore Ø5.8–6.0 × 3.2–3.5 mm |
| M3 nuts, plain | ? | 5.35 mm across flats × 2.4 mm | on hand | General | Trap ~5.6–5.7 AF × 2.6 mm |
| M3 nuts, nyloc | ? | 5.43 mm across flats × 4.0 mm | on hand | Vibrating/rotating joints | Trap ~5.7 AF × 4.2 mm |
| GT2 belt | ? | | on hand | Pan + tilt drives | Pulleys to be 3D printed |
| Carbon-fibre tube | 3 | 10 mm OD, ~280 mm long, ID ? | optional | **Tripod legs** to raise the turret off the desk (Peter's idea), or a sensor mast for the Kinect + C930 | Join with epoxy into printed hub/foot sockets, or clamp sockets with an M3 pinch screw. Cut with a fine saw and masking tape (wear a mask; the dust is an irritant) |
| Aluminium tube | 4 | 127 mm long, 13 mm OD / 11 mm ID (1 mm wall) | on hand | Stiff **spacer pillars** for the firing-section frame (cut to 40 mm; replaces the printed Ø10 pillars), and/or masts and standoffs (camera bracket, hopper support) | Locate in printed sockets or end caps, clamped by an M3 screw/threaded rod through the middle. Cuts with a hacksaw or pipe cutter. Too small for the Malteser bore (needs ~23 mm) |

## Fabrication & software

| Item | Qty | Key specs | Status | Planned use | Notes |
|---|---|---|---|---|---|
| Creality K2 Plus 3D printer | 1 | 350 × 350 × 350 mm, PLA/PETG/TPU/ABS | on hand | All printed parts | |
| Creality CFS multi-colour unit | 1 | | on hand | Multi-colour shell (white / grey / red eye) | |
| PLA / PETG filament | many | Almost any colour | on hand | Structure, shell | |
| TPU filament | ? | | ? | Flywheel tyres | Fallback: O-rings in grooved PETG wheels |
| Autodesk Fusion 360 | — | | on hand | Primary CAD | |
| SolidCraft | — | Gear generators | on hand | Fallback CAD, gears | |

---

## To buy (from the current design)

| Item | Qty | Key specs | Why | Notes |
|---|---|---|---|---|
| Slotted optical / IR break-beam sensors | 4 | | 2 × flywheel speed, 2 × muzzle chronograph | Sold in packs |
| Spare HP CB760-60030 motor | 1 | | Only 2 on hand | Cheap used on eBay |
| Servo power supply (buck or UBEC) | 1 | 5–6 V, ≥3–5 A | Keep servo surges off the logic rail | |
| E-stop button | 1 | | Cuts 12/15 V and 24 V motor rails | |
| Arm switch | 1 | Toggle or key switch | No shot without it | |
| LED ring / NeoPixels | 1 | | Red "eye" + status | |
| Speaker setup | 1 | I²S amp (e.g. MAX98357A) + small speaker, or USB speaker | Portal-style beeps | Decide later |
| Capacitors | few | ≥100 µF (buck input), ≥470 µF (servo rail) | Power stability | |
| Metal GT2 20T pulley | 1 | 5 mm bore | Optional: pan motor | Printed is fine to start |
| Lazy-susan bearing | 1 | | Optional: only if the printed turntable wobbles | |
