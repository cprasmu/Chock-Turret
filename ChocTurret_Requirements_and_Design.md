# ChocTurret: Requirements & Design

| | |
|---|---|
| **Status** | Draft v0.2. Requirements capture only, **no build started** |
| **Owner** | Peter |
| **Last updated** | 21 Dec 2026 (web UI v1 built and running in simulation; Kinect USB reset) |
| **Build gate** | No CAD, code or purchasing until Peter approves this document |

Items marked **[A]** are assumptions I've made that need confirming. Items marked **[TBC]** need measuring or testing.

---

## 1. Purpose

A turret that watches a room, picks out a person, and when that person **waves their left hand**, lobs a single **Malteser** on an arc they can easily catch in their mouth.

## 2. Scope

**In scope (v1)**
- Detecting and tracking people in the room
- Recognising a left-hand wave as the trigger
- Locating the target's mouth in 3D
- Computing and aiming a catchable trajectory
- Hopper, single-shot feed, launcher
- Calibration routine, safety interlocks, basic user feedback (light/sound)
- **Python backend** and **web UI** (live camera views, status, control, calibration, logs)

**Out of scope for v1** [A]
- Leading a moving target (we assume the person stands still after waving)
- Several people being served at once
- Native phone app (the web UI should work in a phone browser instead)
- Mobile base

## 3. Use scenario

1. **Idle**: turret watches the room and tracks anyone in view.
2. **Trigger**: a person waves their *left* hand.
3. **Armed**: turret **beeps**, turns to face them and starts a **countdown** (audible, ~2–3 s [TBC]) so they can stand still and open their mouth.
4. **Cancel (any time during the countdown)**: person raises **both hands** above their head → countdown aborts, cancel sound, back to Idle.
5. **Fire**: turret updates the mouth position, sets pan / elevation / launch speed, and fires one Malteser on a lob.
6. **Cooldown**: short pause, back to Idle. A new wave is needed for every shot.

Firing is on countdown, **not** on open-mouth detection (decided D-009). The turret also aborts automatically if it loses track of the person or they move away.

## 4. The payload: Maltesers

Milk chocolate shell around a light honeycomb (malt) centre. Light for its size, so **air drag is not negligible** and the coating is fragile and melts.

| Property | Estimate | Status |
|---|---|---|
| Mass | ~2 g each (a 37 g bag holds roughly 18–20) | [TBC] weigh 20 samples |
| Diameter | ~15–20 mm, noticeably irregular | [TBC] measure min/max on 20 samples |
| Shape | Roughly spherical, lumpy | — |
| Fragility | Shell cracks under hard squeeze; surface smears and melts with heat or rubbing | [TBC] squeeze/scuff test |

**Why this matters:** the spread in size drives the hopper/feeder bore and flywheel gap, and the spread in mass and size drives launch-speed consistency, which is the biggest single driver of accuracy (see §8).

**Action 0:** measure a sample bag (mass, min/max diameter) before any mechanical design.

## 5. Requirements

### 5.1 Functional

| ID | Requirement |
|---|---|
| FR-1 | Detect people within the working range: **typical 2.5 m** (confirmed), design range ~1.5–4 m [A] |
| FR-2 | Track the target's **mouth position in 3D** at ≥10 Hz [A] |
| FR-3 | Recognise a **left-hand wave**: wrist above the shoulder, ≥2 side-to-side swings within ~1.5 s. "Left" means the person's own left (careful with mirrored camera images) |
| FR-3a | **Arm sequence**: wave → beep → audible countdown → fire |
| FR-3b | **Cancel gesture**: the target raising **both hands** above head height during the countdown aborts the shot (cancel sound). Auto-abort on lost track |
| FR-4 | **Multiple people may be in view** (confirmed). Each person gets a persistent track ID. The person who waved is **locked as the target** until the shot or a cancel, even if others move around or also wave. Everyone else is ignored for that shot |
| FR-4a | If the target is lost, swaps identity, or the lock is ambiguous (e.g. two people overlapping), the shot is **aborted**, never redirected to someone else |
| FR-5 | Compute a launch solution (pan, elevation, exit speed) for an **arcing lob that arrives descending** into the mouth |
| FR-6 | Feed **exactly one** Malteser per shot. Detect empty hopper and misfeeds/jams |
| FR-7 | Launch with **repeatable, controllable exit speed** |
| FR-8 | Pan/tilt aiming with automatic homing on power-up |
| FR-9 | User feedback: tracking / armed / firing / empty / fault, through an LED ring and **sound** (see FR-9a) |
| FR-9a | **Sound style (for now): a double beep in the style of the Portal turret** (bright, synthy two-tone chirp). Sounds will be **our own synthesised originals in that style**, not audio taken from the game. Events: target acquired / armed = double beep; countdown ticks; fire; cancel (falling tone); hopper empty; fault. Sound files are swappable later (e.g. voice lines) |
| FR-10 | **Calibration mode**: fire at known targets, record where shots land, fit a correction model |
| FR-11 | **Web UI + Python backend**: see §5.4 |
| FR-12 | Log every shot: target position, solution, measured exit speed, outcome |

### 5.2 Non-functional

| ID | Requirement |
|---|---|
| NFR-1 Accuracy | ≥80% of shots land within **±75 mm** of the mouth at 2.5 m (stretch goal ±40 mm). People move their head to catch, so ±75 mm is likely "catchable" [A] |
| NFR-2 Latency | Wave → shot within ~3 s, including the countdown |
| NFR-3 Capacity | Hopper holds **20 Maltesers** (confirmed). See §7.6: a straight tube for 20 would be ~400 mm tall, so the hopper shape needs thought |
| NFR-9 Look | **Portal-turret-inspired styling** (confirmed): our own design in that spirit, see §7.11 |
| NFR-4 Noise | Quiet enough for a living room: silent stepper drivers, no compressor |
| NFR-5 Hygiene | Every part touching chocolate is smooth, removable and washable. Food-contact-friendly plastic (e.g. PETG) and wheel material |
| NFR-6 Size | **Desk-mounted at the front edge, facing the room** (confirmed), with a monitor/lamp nearby. Tabletop unit, ~300 mm cube footprint [A]. Launch point ≈ 0.9–1.0 m above the floor. The turret should sit forward of the monitor so the arc and the Kinect's view are clear |
| NFR-8 Targets | **Standing adults** (confirmed). Design mouth height ~1.45–1.80 m [A], i.e. ~0.5–0.9 m above the launch point |
| NFR-7 Standalone | **Runs standalone on the Pi 5** (+ ESP32), confirmed. The Mac is for development only |

### 5.3 Safety (these are requirements, not nice-to-haves)

| ID | Requirement |
|---|---|
| SR-1 | **Lob only**: minimum launch elevation (e.g. ≥35°) enforced in firmware, so no flat shots at a face |
| SR-2 | **Hard cap on exit speed** (e.g. ≤8 m/s [TBC]) in firmware *and* by motor/wheel choice, so a software bug can't make it fire hard |
| SR-3 | Fires only at a confidently tracked face with a fresh wave trigger, never on lost track or low confidence |
| SR-4 | **Arm switch** and an easy-to-reach **e-stop** that cuts motor power |
| SR-5 | Flywheels and belts guarded. No fingers near spinning parts |
| SR-6 | **Adults only.** Catching food in the mouth is a choking risk, so not for young children. No firing at anyone who hasn't waved |
| SR-7 | The web UI can never bypass SR-1…SR-4. Manual fire from the UI needs the physical arm switch on, and the limits stay enforced by the ESP32 |
| SR-8 | **Clear line of fire**: no shot if another person (or their arm/head) is detected near the predicted trajectory between turret and target |
| SR-9 | Desk-mounted: the trajectory must clear desk-top objects (monitor, lamp). Configurable "no-fire zones" in the UI [A] |

### 5.4 Web UI & backend

**Backend: Python** (Peter's preference)

| ID | Requirement |
|---|---|
| UI-1 | Served by the backend; opens in any browser on the home network (Mac, laptop, phone) |
| UI-2 | **Main view: Kinect RGB live** with overlays: detected people, skeleton joints, selected target, mouth marker with distance, wave-detector state, **predicted trajectory arc** |
| UI-3 | **Depth view**: colourised Kinect depth, switchable or blended over RGB |
| UI-4 | **C930 auxiliary view**: second panel (picture-in-picture or side-by-side). Later option: fused view with Kinect-derived overlays projected onto the C930 image (needs camera-to-camera calibration, see §7.10) |
| UI-5 | **Status panel**: state machine state, armed/disarmed, e-stop, hopper level, flywheel RPM (target vs actual), pan/tilt angles, last exit speed, CPU/FPS |
| UI-6 | **Manual mode with projected target**: click a point on the live image (or a detected person). The turret aims there, and the UI draws the **predicted trajectory and landing point** on the video. **Fire whenever you like** with a Fire button (confirmed). Also: jog pan/tilt, spin up/down flywheels, single test feed. Manual fire still needs the arm switch on, and the speed/elevation limits still apply (SR-7) |
| UI-7 | **Calibration page**: sensor-to-turret calibration, ballistic calibration (fire at marked targets, enter or detect landing points, fit correction table) |
| UI-8 | **Shot log**: table of past shots with key numbers and outcome (catch / miss + rough miss direction), CSV export |
| UI-9 | **Settings**: speed cap, elevation limits, wave sensitivity, countdown length, sounds on/off |
| UI-10 | Latency: video in the UI ≤ ~200 ms behind real time on the LAN [A] |
| UI-11 | Optional: record short video clips of each shot (great for tuning, and fun) |

## 6. Hardware pool

This is a **pool of parts available**. Not everything needs to be used: we pick what fits the design best. Peter will add more parts as he thinks of them.

> **Master parts list: [`Components_Catalog.md`](Components_Catalog.md).** Add new finds there. The tables below explain how parts are used in the design.

### 6.1 Electronics, sensors, compute

| Item | Likely role |
|---|---|
| Microsoft Kinect V1 | **Primary sensor**: RGB + depth (gives distance to the mouth, which is essential for range). Needs its own 12 V supply |
| Logitech C930e webcam | **Auxiliary view** in the web UI (wider field of view, sharper image). Could also assist tracking later. No depth |
| Raspberry Pi 5 | **Main brain**: vision, gesture, ballistics, high-level control |
| Raspberry Pi 3B (probably) | **Not suitable as the main brain**: quad Cortex-A53 at 1.2 GHz with 1 GB RAM, and USB 2.0 shared with Ethernet. Multi-person pose + Kinect stream + web server would run at only a few frames per second. Also not a real-time motor controller (same Linux timing issue as the Pi 5). Spare, not in the design |
| Mac mini (M6) | Development, calibration analysis, fallback vision host if the Pi is too slow |
| ESP32 DevKit V1 | **Real-time controller**: steppers, flywheel speed loop, feeder, sensors, safety interlock |
| NEMA17 steppers | Pan and tilt axes |
| Standard RC servos + **one 9 g micro servo** | 9 g servo: feeder escapement or pusher. Standard servo: the other feeder action if needed. Side panels (later) need two more small servos |
| **TMC2209 stepper drivers** (on hand) | Pan and tilt NEMA17s. Quiet StealthChop mode. UART link to the ESP32 for current setting and stall detection |
| **IR proximity sensor ×1: FC-51** (confirmed) | Reflective IR obstacle sensor, digital output, range set by a trimmer pot. **Ball-present sensor at the feeder cradle**, mounted a few mm from the ball. Dark brown chocolate reflects IR less than white surfaces, so test detection on a real Malteser [TBC]. Shield it from daylight. Too slow and imprecise for speed sensing or the chronograph (slotted optical sensors are used there) |
| **24 V supply, 60 W (2.5 A)** (confirmed) | Steppers. See §7.8 |
| **Flywheel supply: USB-C PD trigger board** (fixed-voltage output, selectable **5 / 9 / 12 / 15 / 20 V**; corrected, it does offer 15 and 20 V) fed by an **Apple ~96 W USB-C power adapter** (Peter thinks) | The adapter is listed (by third-party sellers) as offering 5 V / 9 V / **15 V 3 A** / 20 V, with **no 12 V** (12 V is an optional, rarely supported PD level), so a 12 V setting would likely fall back to 9 V. **Set the board to 15 V** (option A in §7.8). Parts on hand, nothing to buy |
| **Micro switches ×2** | Homing switches for pan and tilt |
| **HW-133A-F buck converter** (on hand) | MP1584EN-based step-down module: **4.5–28 V in, 0.8–20 V out (trimmer), 3 A peak / ~2 A continuous** without extra cooling, ~1 MHz, small (22 × 17 mm). **Role: 24 V → 5 V logic rail** for the ESP32, FC-51, slot sensors, PAT9125 and a small LED ring. **Not for the servos** (a standard servo can pull 1–2 A+ when it stalls or starts, causing brownouts) and **not for the flywheels** (start-up surge of two motors may exceed 2 A). 24 V is within its 28 V limit but with little margin: add a 100 µF+ capacitor on its input and set the output to 5.0 V with a multimeter **before** connecting anything |
| **PAT9125EL optical tracking sensor** (from a Prusa filament sensor) | Laser optical-flow sensor (like a mouse sensor), I²C. Max tracking ~30 in/s (~0.76 m/s), so **too slow for flywheel or ball-flight speed** (6–8 m/s). Possible uses: (1) **missed-step check on pan/tilt**, reading the turntable rim or tilt sector directly (pan rim speed ~0.4 m/s at 180°/s), so the ESP32 can tell if a stepper slipped; (2) ball present/moving in the feed chute (jam detection), as Prusa uses it to detect filament presence and motion. Optional, not in the baseline design |
| Kinect power supply | Kinect's own 12 V adapter (confirmed). Motor power is separate (see §7.8) |
| DC motors: **HP CB760-60030** | Ø24 × 30.8 mm brushed DC (Mabuchi-made paper-feed motor from HP DeskJet printers). Listed as **12 V nominal, 2 mm shaft**, with a knurled pinion on the shaft. **Very likely no built-in encoder** (DeskJets put the encoder on the paper roller). **Flywheel candidate**, see §7.5a. **Quantity: 2** (exactly enough, no spare). Used ones are cheap on eBay, so a spare is worth getting before the bench test. [TBC: no-load RPM and current at 12 V] |
| Motor controllers: **L298N dual H-bridge modules** (several) | One module drives **both flywheel motors** (one channel each). PWM on the ENA/ENB pins from the ESP32, which works with 3.3 V logic. Notes: (1) the L298N loses ~2 V inside, so a 12 V supply gives the motor ~10 V, which is fine at our modest RPM [TBC in bench test]; (2) it runs warm. The modules **have heatsinks fitted** (confirmed), so just leave some airflow around them inside the body; (3) its "brake" mode (both inputs equal) can stop the flywheels quickly. **Not used for the NEMA17s**: no current control or microstepping there, so TMC2209 drivers are still proposed |
| **3D printer: Creality K2 Plus + CFS** (multi-colour unit, confirmed) | Enclosed CoreXY, **350 × 350 × 350 mm** build volume, prints PLA / PETG / TPU / ABS. Multi-colour parts possible (white body, grey accents, red eye diffuser). Structure, hopper, feeder, wheel hubs, shell. Big enough to print each shell half in one piece. TPU → flywheel tyres |

### 6.1a CAD software

| Tool | Notes |
|---|---|
| **Autodesk Fusion 360** (available, and I can drive it directly in this setup) | Fully parametric, so key sizes can be **user parameters** that update the whole model: Malteser diameter, bore clearance, M3 counterbore/nut trap, 608 seat, belt spacing. Exports STEP / STL / 3MF |
| **SolidCraft** (available, and I can drive it directly in this setup) | Has built-in **gear generators** (spur, helical, bevel, worm, rack, planetary, cycloidal), useful for any geared drive (e.g. motor pinion → flywheel gear, feeder indexer) |

**Decision: Fusion 360 is the primary CAD tool** (Peter), and the main assembly lives there. **SolidCraft is the fallback** if we hit problems in Fusion, and can also be used for standalone parts it does better (e.g. gears). Repo layout: `cad/` for native files + STEP exports, `print/` for STL/3MF ready to slice. No CAD work starts until the design is approved.

### 6.2 Mechanical

| Item | Details | Likely role |
|---|---|---|
| Skateboard bearings | Standard **608** size (confirmed): 8 mm bore × 22 mm OD × 7 mm wide. Printed bearing seat: Ø22.1–22.2 mm press fit [TBC test print] | Tilt-axis pivots, flywheel axles, belt idlers, pan support rollers |
| Brass rods | 100 mm long, diameters **2, 2.5, 3, 4, 5, 6, 8 mm** (confirmed). Bearings fit the 8 mm rod (confirmed) | **8 mm**: tilt pivot shaft, flywheel axles (in 608s). **5–6 mm**: feeder pusher slide rails, escapement spindle. **3–4 mm**: hinge pins, gate pivots. **2–2.5 mm**: fine pins, sensor-flag spindles |
| M3 cap-head screws and nuts | Lengths **up to 40 mm** [A: a range of lengths below that]. Measured head: **Ø5.2 mm × 3.0 mm deep** | General fastening. Printed-part design rules below |

**M3 printed-part design rules** (tune after a test print):
- Clearance hole: Ø3.3–3.4 mm
- Head counterbore: **Ø5.8–6.0 mm × 3.2–3.5 mm deep** (from the measured 5.2 × 3.0 mm head, plus print clearance)
- Nuts available (measured): **plain 5.35 mm across flats × 2.4 mm**; **nyloc 5.43 mm across flats × 4.0 mm**
- Nut trap, plain: hex **~5.6–5.7 mm across flats × 2.6 mm deep**
- Nut trap, nyloc: hex **~5.7 mm across flats × 4.2 mm deep**. Use nyloc on anything that vibrates or rotates (flywheel mounts, motor brackets, pivots)
- One shared hex size (~5.7 mm AF) fits both nut types, so the trap depth decides which one goes in
- Self-tapping directly into plastic: Ø2.6–2.8 mm pilot hole for light-duty parts only
- Max clamp stack ~37 mm (40 mm screw minus nut engagement)

Notes:
- 100 mm rod length limits shaft spans, so it suits the tilt yoke (~80 mm between bearings) and flywheel axles fine.
- Brass is soft, so set screws need a flat filed on the rod, or use clamp-style printed hubs.

### 6.3 To buy

**Already on hand (no need to buy):** TMC2209 drivers, GT2 belts (pulleys 3D-printed), 2 micro switches, 1 IR proximity sensor, 1 × 9 g servo, L298N boards, Kinect PSU.

**Probably need to buy [TBC]:**
- **4 × slotted optical / IR break-beam sensors**: 2 for flywheel speed, 2 for the muzzle chronograph (cheap, sold in packs)
- Spare CB760-60030 motor
- E-stop button, arm switch (toggle/key switch)
- Servo power: 5–6 V buck or UBEC rated ≥3–5 A (the HW-133A-F handles the logic rail only)
- LED ring / NeoPixels (eye + status)
- Speaker setup (decide later)
- Optional: metal GT2 20T pulley for the pan motor (printed is fine to start)
- Optional: lazy-susan bearing, only if the printed turntable (§7.7) proves wobbly

## 7. Design concept

### 7.1 System architecture

```
 ┌──────────────┐  USB   ┌────────────────────────────┐  USB serial  ┌──────────────────────────┐
 │ Kinect V1    │──────▶ │ Raspberry Pi 5             │────────────▶ │ ESP32                    │
 │ RGB + depth  │        │ • person / pose tracking   │ ◀──────────── │ • pan & tilt steppers    │
 └──────────────┘        │ • wave detection           │   status     │ • flywheel speed control │
                         │ • mouth 3D position        │              │ • feeder servo           │
                         │ • ballistic solver         │              │ • break-beam / chrono    │
 ┌──────────────┐  USB   │ • state machine, logging   │              │ • arm switch, e-stop     │
 │ C930 webcam  │──────▶ │ • Python web backend       │              └──────────────────────────┘
 │ (aux view)   │        └─────────────┬──────────────┘
 └──────────────┘                      │ HTTP + WebSocket (home LAN)
                              ┌────────▼─────────┐
                              │ Browser: web UI  │  Mac mini / laptop / phone
                              └──────────────────┘
```

The Mac mini is for development and heavier calibration analysis. It's also the fallback vision host if the Pi 5 proves too slow (in that case the backend moves to the Mac and the ESP32 stays the same).

**Why a microcontroller as well as the Pi 5?** (Peter asked; under discussion, D-004)
1. **Step timing:** with 1/16 microstepping and a 1:5 belt, the pan axis needs ~16,000 steps per turn. Smooth, fast moves mean pulse trains of ~10–20 kHz with accurate acceleration ramps. Linux on the Pi is not real-time, and a busy vision process causes timing jitter, so moves get rough or lose steps. (The `pigpio` library, used for hardware-timed pulses on older Pis, doesn't support the Pi 5.)
2. **Flywheel speed loop:** counting sensor pulses and adjusting motor PWM ~1,000 times a second, steadily, is what gives consistent exit speed (risk R1).
3. **Safety independent of Linux:** if the Pi's software hangs mid-shot, the ESP32 watchdog stops the flywheels and freezes the axes. Speed and elevation limits live where a bug in the vision code can't override them.
4. **It's already on hand** and costs ~£5 if replaced.

**Pi-only alternative**, if preferred: the TMC2209 can generate its own steps in velocity mode over UART, and the flywheels could run open-loop PWM from the Pi's hardware PWM pins. Simpler wiring, but rougher motion, less consistent shots, and no independent safety layer. **Recommendation: keep the ESP32.**

Split of duties: the **Pi decides where to shoot** and the **ESP32 makes it happen** with tight timing. The ESP32 also owns the safety limits (SR-1, SR-2, SR-4), so they hold even if the Pi crashes.

### 7.2 Sensing: finding the mouth in 3D

- **Recommended:** Kinect V1 through the open-source `libfreenect` driver, which gives RGB and depth streams on Linux and macOS.
- Microsoft's original skeleton tracking (OpenNI/NITE) is closed-source and x86-only, so it **won't run on the Pi 5 or an Apple-silicon Mac**. Instead:
  1. Run a modern 2D pose + face-landmark model (e.g. MediaPipe Pose / Face Landmarker) on the Kinect RGB image. It gives wrists, shoulders and lip landmarks.
  2. Look up the **depth at the mouth pixel** in the registered depth image, which gives the mouth's 3D position.
- **Multi-person tracking**: the pose model must handle several people per frame, with a tracker (e.g. IoU / position-based, helped by Kinect depth) giving stable IDs. Candidates: MediaPipe Pose Landmarker in multi-pose mode, or a YOLO-pose model (multi-person by design). **Benchmark both on the Pi 5** [TBC], since frame rate drops as people are added.
- **Camera mounting (confirmed):** the C930 is mounted **in line directly above or below the Kinect's RGB lens** (same vertical axis) on one rigid bracket, to keep parallax between the two views small. Note the Kinect's RGB lens isn't at its centre (the IR projector and IR camera flank it), so align to the RGB lens itself.
- **Sensor mounted fixed** (on the base, not on the moving turret). A one-off calibration finds the sensor-to-turret transform. Simpler and more stable than a moving camera.
- Kinect V1 nominal specs: 640×480 @ 30 fps, depth usable ~0.8–4 m, depth noise grows with distance (a few mm at 1 m, a few cm at 4 m) [TBC on the actual unit].
- **Risk:** pose-model frame rate on the Pi 5 [TBC]. Fallback: run vision on the Mac mini and send targets to the ESP32 over the network.

### 7.3 Gesture: left-hand wave

- Use the person's left wrist/elbow/shoulder landmarks. Condition: wrist above shoulder **and** wrist x-position oscillates ≥2 times within a ~1.5 s window, with minimum amplitude ~15 cm.
- Handedness check: the camera image is not mirrored, so the person's left hand appears on the *right* of the image. Test this explicitly.
- Debounce: one wave = one shot, then a cooldown.

Cancel gesture: both wrists above the head (above the nose landmark) for ≥0.3 s. Checked continuously during the countdown.

### 7.4 Ballistics: making it catchable

- A **high lob** (~50–65° elevation) means the Malteser arrives *descending* and relatively slowly, so it's easier and safer to catch.
- Ballpark (no drag): 3 m away, same height, 60° launch → about **5.8 m/s** exit speed, **~1.0 s** flight time.
- Desk case (the real case): launch ~0.95 m high, a standing adult's mouth ~1.55 m high (+0.6 m), 2.5 m away, 60° launch → about **5.7 m/s** (no drag). The solver handles height difference directly.
- Tilt range check: at the closest range (~1.5 m) to a tall person (+0.9 m), a lob still needs well under the 75° tilt limit, so ~35°–75° covers the design envelope [TBC in solver]. A 2 g Malteser at that speed carries very little energy, roughly a gentle underarm toss.
- Drag: for a ~2 g, ~18 mm sphere, terminal velocity is roughly 15–17 m/s, so at 5–6 m/s drag takes off a noticeable chunk of range. The solver uses a **point-mass model with quadratic drag**, solved numerically, plus an **empirical correction table** from calibration shots.
- Solver output: pan angle, elevation, flywheel speed. Choose a fixed lob angle and vary speed, or fix speed and vary angle. To be decided after testing (§8).

### 7.5 Launcher: options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Twin flywheels** (your idea) | Ball pushed between two counter-rotating wheels | Exit speed ≈ wheel surface speed, so fairly **insensitive to ball mass**; speed adjustable electronically; fast repeat; well-proven (Nerf-style blasters) | Wheel speed drops as each ball passes; ball-size spread changes grip/compression; may scuff or smear chocolate |
| B. Single flywheel + curved hood | One wheel rolls the ball along a fixed hood | Simpler, one motor | Adds spin (curving flight); more sensitive to ball size |
| C. Spring plunger | Servo/stepper cocks a spring, releases | Gentle, quiet, no fast spinning parts | Speed varies with ball mass; speed adjustment is mechanically fiddly |
| D. Catapult arm | Stepper-driven arm throws the ball | Very gentle on chocolate, fun to watch, speed set by arm speed | Release-point consistency is hard; slower to reload |
| E. Pneumatic | Air puff down a barrel | Very consistent if regulated | Compressor/tank noise and complexity |

**Recommendation:** start with **A (twin flywheels)**, with:
- Soft, food-safe wheel surface (e.g. silicone or foam tyre), **adjustable gap** set ~2–3 mm under ball diameter [TBC from squeeze test]
- **Closed-loop wheel speed** (encoder or hall sensor on each motor, PID on the ESP32), with heavier wheels (more inertia) so speed sag per shot is small
- An **IR chronograph** (two break-beams ~50 mm apart) at the muzzle to measure every shot's actual exit speed, for calibration and logging

Keep **D (catapult)** as plan B if the flywheels damage the chocolate or can't hold speed.

### 7.5a Flywheel motors: can the HP CB760-60030 do it?

**Speed needed:** exit ~5–7 m/s, plus some slip, so wheel surface ~6–8 m/s. With a **Ø50 mm wheel** that's roughly **2,300–3,100 RPM**, which is modest for a small brushed motor. Likely OK at 12 V [TBC by test].

**Proposed arrangement:**
- **Don't hang the flywheel on the 2 mm motor shaft.** The motor's small sleeve bearings aren't meant for a heavy wheel. Instead, mount each flywheel on an **8 mm brass axle in two 608 bearings**, driven from the motor by a small belt or by the motor's existing pinion meshing with a printed gear. This gives a free choice of gear ratio, protects the motor and allows a heavier wheel (more inertia, so less speed drop per shot).
- **Add our own speed sensing** on each flywheel axle: printed slotted disc + IR slot sensor, or a small magnet + hall sensor. The ESP32 runs closed-loop speed control.
- **Driver:** one **L298N** module (on hand), one channel per flywheel, PWM from the ESP32 (~1–20 kHz [TBC for quietest running]). Upgrade path if heat or voltage drop is a problem: a MOSFET driver (e.g. TB6612FNG or a simple logic-level MOSFET per motor).
- **Tyres:** TPU printed tyres (test a couple of shore hardnesses / infill densities) if TPU is available [TBC]. Without TPU: rubber O-rings seated in grooves on a PETG wheel, or a silicone tube sleeve.

**Bench test before committing** (part of Phase 1):
1. No-load RPM and current at 12 V (use a phone strobe/tachometer app or a temporary slot sensor)
2. Spin-up time with a test wheel, and speed drop when a Malteser passes through
3. Temperature after 20 shots

If they fall short: fall back to 370/380-size hobby motors or small brushless outrunners with ESCs.

### 7.6 Hopper & feeder

- **Tube hopper**, bore sized from the measured max diameter + clearance (likely ~22–24 mm) [TBC]. Gravity-fed, removable for washing.
- **Capacity problem:** 20 balls × ~20 mm in a single straight column is **~400 mm tall**, which is too tall for a desk turret and spoils the look. Options:

| Hopper option | Notes |
|---|---|
| **Helical / spiral tube** wound around the tilt axis or inside the body | Compact, keeps single-file order, prints well. Needs a smooth, gentle slope to avoid jams. **Front-runner** |
| Zig-zag ramp (balls roll down alternating ramps) | Easy to print, hidden inside the body, slightly bulkier |
| Two parallel columns, ~200 mm each, merging at a Y | Simple but the merge point can jam |
| Small bulk bin + rotating indexer disc (like a gumball machine) | Very compact. Agitation may scuff chocolate |
- **Escapement**: a servo-driven rotary indexer or a two-gate "airlock", which lets exactly one ball drop into a staging cradle. Avoids jams from the stack pressing on the pusher.
  - **Alternative to keep in mind (Peter: keep a note):** drive the rotary indexer with the **HP CB605-60043** motor through a **printed worm wheel**. Its built-in encoder (slotted disc + optical sensor) lets the ESP32 index exactly one pocket per shot and confirm the move, and a worm drive usually can't be back-driven, so the wheel holds still between shots. Worm measured at Ø5 mm, ~2 mm pitch (possibly module 0.6). Still to measure: 10-thread length, number of starts, motor voltage, encoder wires. SolidCraft's worm-wheel generator can make the matching wheel. Print with a 0.2–0.25 mm nozzle if possible (small teeth). See `Components_Catalog.md`
- **Pusher**: servo arm (or small linear actuator) pushes the staged ball into the flywheels.
- **Sensors**: break-beam at the cradle (ball present / hopper empty), the chronograph confirms the ball actually left.
- Open point: does the hopper ride on the tilt axis (simpler feed path, more moving mass) or stay on the pan base with the feed passing through the tilt pivot?

### 7.6a Concept v2: hopper + firing mechanism with tilt (pending review)

![Hopper and firing mechanism concept v2](docs/hopper_launcher_concept_v2.svg)

Schematic only, not to scale. **Tilt is kept** (Peter: it should help accuracy, because we can choose both arc and speed and keep the flywheels in their most consistent speed band).

**Key idea: feed through a hollow tilt pivot.** The spiral hopper must stay upright, so it sits on the **pan stage beside the tilting cradle**, not on it. The breech sits **on the tilt axis**, so its entry point doesn't move as the barrel tilts. The hopper's chute runs along the tilt axis and enters the breech from the side through a **hollow pivot**: a printed ring running on 608 rollers (like the turntable). The other side of the cradle pivots on a normal 8 mm brass stub in a 608.

Shot sequence:
1. Maltesers wait single-file in the **spiral hopper** (~1.8 turns, ~40 mm radius, ~12° slope, ~110 mm Ø × ~120 mm tall, ~23 mm bore [TBC from measurements]). Fixed upright on the pan stage
2. **Escapement wheel** (9 g servo, one pocket) releases exactly one ball into the chute
3. The ball rolls along the chute, **through the hollow pivot**, into the breech. The barrel always slopes up from the breech (35–75°), so the ball settles against the pusher
4. **FC-51** confirms a ball is in the breech, otherwise it's a jam or the hopper is empty
5. Flywheels at speed → **pusher servo** (rides on the cradle) pushes the ball into the nip
6. **Twin flywheels** (Ø50 mm, grooved tyres, gap ≈ ball − 2 mm, slotted mounts), one either side of the barrel, same speed (no spin). 8 mm brass axles in 608s. Each CB760 motor behind its wheel via 1:1 coupler (belt if the bench test says so)
7. **Chronograph** (2 IR gates) measures every shot's exit speed

**Tilt drive:** NEMA17 (TMC2209) → GT2 belt → printed **belt sector** on the cradle around the pivot (~1:4–1:5), homed with micro switch #2. Range 35–75° (SR-1 minimum elevation kept).

**Things to verify in CAD / testing:**
- Chute slope through the pivot (≥ ~10°) and a smooth bore so balls don't stall at the hand-over
- The pivot ring bore must pass a ball with clearance (~25 mm+), so the ring is roughly Ø40–50 mm outside
- Cradle balance: flywheels + motors are the heaviest tilting parts. Put the pivot near the centre of mass so the tilt motor isn't fighting gravity (or add a small counterweight)

*Concept v1 (fixed 60° barrel, no tilt) was rejected in favour of this. Its diagram is kept at `docs/hopper_launcher_concept_v1.svg` for reference.*

### 7.6b Firing section: detailed model v1 (Fusion 360, for review)

A separate Fusion design containing only the firing section (no tilt, no hopper), shown at 45° because the barrel always points uphill in use. It is a direct (non-parametric) model built from accurate primitives. Once dimensions are confirmed it will be rebuilt parametrically.

| Load | Push | Launch |
|---|---|---|
| ![](docs/firing_section_1_load.png) | ![](docs/firing_section_2_push.png) | ![](docs/firing_section_3_launch.png) |

**How it works:** the Malteser enters the breech from the side through the input tube and rolls back against the breech's rear wall (barrel uphill). A **standard RC servo** below the barrel swings a printed **arm (46.5 mm reach)** up through a 7 mm slot in the barrel floor (and a notch in the rear wall), sweeping the ball ~40 mm up the bore. Both tyres start to grip it when its centre is ~40 mm from rest. At the nip (48 mm) it is squeezed ~1 mm per side in the tyre grooves, it's released by ~60 mm, and the wheels fire it out through the muzzle barrel and the two chronograph gates. The arm swings back below the floor so the next ball can drop in. Servo travel used: ~55° of useful push (≈ +30° → −25°), full swing 50° back to 40° forward.

**Changes vs concept v2:**
- **Flywheels moved to either side of the barrel** (axes vertical, motors standing up on top), not above/below. With top/bottom wheels, the pusher arm would hit the lower wheel. Side wheels leave the space under the barrel free for the arm
- **Flywheels much closer to the breech** (nip 48 mm from ball rest): short push, and the heavy wheels/motors sit near the future tilt pivot
- Pusher is a **swinging arm on the standard servo** (more speed/torque than the 9 g)

**Key dimensions (assumed, to confirm):**

| Item | Value |
|---|---|
| Malteser | Ø20 mm (TBC: measure 20) |
| Bore | Ø23 mm |
| Flywheels | Ø50 mm (PETG hub Ø40 + TPU tyre with a 1.5 mm deep, R10 ball groove all round), 12 mm wide, centres ±32.5 mm from the bore axis, 48 mm from ball rest |
| Wheel gap at nip | 18 mm between groove bottoms (ball − 2 mm, so ~1 mm squeeze per side) |
| Axles | 8 mm brass, each in two 608s (seats Ø22.1 mm in top/bottom plates) |
| Motors | CB760 Ø24 × 30.8 mm on top, in split clamp towers, joined to the axle by a 2→8 mm coupler (1:1) |
| Frame | Two 9 mm plates 135 × 120 mm, four Ø10 spacer pillars, M3 cap screws |
| Servo | Standard size (40 × 20 × 37 mm body, 54 mm flange), horn axis 45 mm below the bore axis, bolted to a mount plate with 4× M3 |
| Arm | 46.5 mm reach, 4 mm thick, Ø8 tip pad |
| Sensors | FC-51 looking into the breech through a Ø5 hole; two slot-sensor chronograph gates 25 mm apart on the muzzle barrel |

**Checked in CAD:** arm swept 55° back → 45° forward in 5° steps with no collision with the frame, flywheels or servo. Ball path up the bore is clear until the tyres grip it (~40 mm), grip is even on both sides, and the ball is free again by ~60 mm, well before the muzzle block (76 mm).

*Fix log: v1 initially had the tyre groove modelled in the wrong place (it bit chunks out of the tyre sides). Once corrected, the groove meant the wheels at ±34 mm wouldn't touch the ball, so the wheel centres moved to ±32.5 mm. Rule for later: wheel centre offset = ball radius + groove-bottom radius − squeeze.*

**Needed to turn this into printable parts:** Malteser measurements; CB760 shaft length and mounting face; the exact servo model and horn; whether TPU is available (fallback: O-ring tyres).

### 7.7 Pan / tilt mechanism

Target accuracy check: at 3 m, a 0.1° pan error ≈ 5 mm sideways, so pointing accuracy is not the hard part.

- **Pan**: NEMA17 + GT2 belt reduction (~1:4–1:5); ±90° range [A]. No lazy-susan bearing on hand, so use a **printed turntable**: a central 8 mm brass shaft in two stacked 608 bearings takes the sideways load, and 3–4 more 608s act as rollers on a printed ring track to carry the weight and stop rocking. Uses parts already on hand. The large pulley is printed into the turntable rim
- GT2 pulleys are 3D-printed (agreed). The small motor pulleys are printed with an M3 nut trap and grub screw onto the NEMA17's D-flat
- **Tilt**: NEMA17 with belt reduction (or direct), range ~30°–75° (SR-1 minimum enforced). Tilt yoke on an **8 mm brass shaft in two 608 bearings**
- TMC2209 drivers (quiet, microstepping), limit switches for homing
- Steppers chosen over RC servos for resolution and repeatability. Servos are used for the feeder.

### 7.7a Audio

- The **Raspberry Pi 5 has no 3.5 mm audio jack**, so sound needs either an **I²S amplifier board** (e.g. MAX98357A, ~3 W) with a small 4–8 Ω speaker on the Pi's GPIO, or a small USB speaker/sound card.
- A piezo buzzer on the ESP32 is too harsh for the Portal-style chirp, so it's a fallback only (e.g. fault beeps if the Pi is down).
- Sounds are generated as WAV files (synthesised: two short sine/square chirps with pitch sweep) and played by the backend with low latency, so the beep lines up with the state change.

### 7.8 Electronics & power

**Power plan (proposed, using the supplies on hand):**

| Rail | Source | Feeds | Notes |
|---|---|---|---|
| **24 V** | 24 V supply | TMC2209s → pan & tilt NEMA17s | Higher voltage gives better torque at speed, so the pan moves faster. TMC2209 is rated up to ~29 V, fine at 24 V |
| **Flywheel rail (15 V in → ~12 V average at motor)** | USB-C PD trigger board **set to 15 V** + Apple 96 W adapter (15 V / 3 A = 45 W) | L298N → flywheel motors | Motors are rated 12 V. The L298N drops ~2 V (~13 V at the motor at full PWM) and the firmware caps PWM so the average never exceeds 12 V. Do **not** run the flywheels straight from 24 V |
| **5 V logic** | **HW-133A-F** (on hand) from the 24 V supply | ESP32, FC-51, slot sensors, PAT9125, small LED ring | ~2 A continuous is plenty for logic. Don't power these from the L298N's on-board 5 V regulator |
| **5–6 V servo** | Separate higher-current buck or UBEC (≥3–5 A) from 24 V [to buy] | Pusher servo (standard), escapement servo (9 g) | Kept apart from the logic rail so servo current spikes can't reset the ESP32. Big capacitor (≥470 µF) at the servos. Grounds joined |
| Pi 5 | Official 27 W USB-C supply | Pi 5 (+ C930 over USB) | Kept separate so motor noise can't crash the Pi |
| Kinect | Its own 12 V adapter (confirmed) | Kinect | — |

- All grounds joined at one point (ESP32, drivers, buck converter)
- The **e-stop cuts the 12 V and 24 V motor rails**. The Pi and ESP32 stay up, so they can report the fault
- **24 V supply: 60 W / 2.5 A (confirmed), which is enough.** Two NEMA17s on TMC2209s at ~1 A coil current typically draw well under 1 A from a 24 V supply, because the drivers chop the current down efficiently. That leaves headroom, so the 24 V supply could also feed the 5 V buck converter if the 12 V supply is small
- **Flywheel ("12 V") rail: open issue.** Peter's planned source is a USB-C PD trigger board on an Apple USB-C adapter. 12 V is an optional level in USB-PD that Apple adapters typically don't offer (they give 5 / 9 / 15 / 20 V), so a board set to 12 V will likely drop to 9 V. After the L298N's ~2 V loss, the motors would see only ~7 V. Options:

| Option | How | Notes |
|---|---|---|
| **A. PD board at 15 V → L298N** | L298N loses ~2 V, so the motor sees ~13 V at full PWM. Firmware caps PWM so the motor's average voltage never exceeds 12 V | The 96 W adapter offers 15 V at 3 A (45 W, plenty). **Peter's board supports 15 V**, so all parts are on hand. **Chosen (proposed)** |
| B. PD board at 15 or 20 V → buck converter to 12 V | Clean 12 V rail | Needs a 3–5 A buck module (cheap) |
| C. 24 V supply → buck converter to 12 V | One mains supply for all motors | 60 W budget gets tight: steppers ~15–25 W + flywheel surges ~15–25 W + 5 V logic ~5–10 W |
| D. Test the actual adapter first | Set the board to 12 V and measure the output with a multimeter | Some adapters do offer 12 V. Takes 2 minutes |

- Current needed on this rail: ~2–3 A at 12 V-equivalent (flywheel start-up surge). The 96 W adapter's 15 V / 3 A level is enough
- Plan: set the trigger board to **15 V** (option A) and check the output with a multimeter before connecting the L298N. Fallback: **C** (24 V supply → buck to 12 V)

- The **arm switch** is read by the ESP32. No shot without it, whether from a wave or from manual mode

### 7.9 Software: Python backend

Proposed stack [A, open to change]:
- **Python 3.11+** on Raspberry Pi OS (64-bit)
- **FastAPI + Uvicorn**: REST endpoints for commands/settings, **WebSocket** for live status and telemetry
- **Video to the browser**: MJPEG streams to start with (simple, low CPU, fine on a LAN). WebRTC later if latency is a problem
- OpenCV / NumPy for image work, MediaPipe (or similar) for pose and face landmarks, `freenect` Python bindings for the Kinect
- `pyserial` for the ESP32 link
- SQLite for the shot log and calibration data. YAML/TOML for settings

Modules:
1. `capture`: Kinect RGB+depth via libfreenect. C930 via OpenCV/V4L2. Each camera in its own thread/process
2. `perception`: pose + face landmarks, mouth 3D position, target selection
3. `gesture`: left-wave detector
4. `ballistics`: drag model solver + calibration table
5. `controller`: state machine (Idle → Armed → Fire → Cooldown → Fault)
6. `link`: serial protocol to the ESP32 (commands, telemetry, heartbeat)
7. `api`: FastAPI app: REST + WebSocket + video streams
8. `storage`: shot log, calibration, settings

Heavy vision runs in a separate process from the web server, so a slow browser can't stall targeting.

**Frontend:** single-page app served by the backend. Framework to decide (plain HTML/JS is enough at first. Svelte or React if it grows). Canvas overlays are drawn in the browser from WebSocket data, so the video stream stays clean and overlays can be toggled.

**ESP32 firmware** (C++/Arduino or PlatformIO): motion control, flywheel PID, feeder sequence, sensors, safety limits, heartbeat watchdog (stops everything if the Pi goes quiet).

### 7.10 Camera fusion (Kinect + C930)

| Level | What it is | Effort |
|---|---|---|
| 1. Side-by-side / picture-in-picture | Two independent streams | Trivial. **Start here** |
| 2. Depth-on-RGB blend | Kinect depth coloured and blended over Kinect RGB (already aligned by the Kinect) | Low |
| 3. Kinect-to-C930 overlay | Project 3D points (mouth, trajectory) from Kinect space into the C930 image | Medium: one-off checkerboard calibration of both cameras' intrinsics and relative pose. Cameras must be rigidly mounted together |
| 4. Full fusion | Use the C930 for pose (sharper, wider), Kinect for depth only | Medium–high. Could improve tracking quality if Kinect RGB proves too low-res |

Since the trajectory is computed in 3D, level 3 lets us draw the predicted arc on the C930 view too. With the C930 mounted in line with the Kinect RGB lens, the views line up closely even before calibration (small vertical offset only), and calibration then fixes the rest.

### 7.11 Styling: Portal-turret-inspired

Our own design in the spirit of the Portal turret (not a copy of the game model). Design ideas:
- **Smooth white, rounded capsule body** on a slim stand, with grey/black accent panels
- **Single red "eye" light** at the front (red LED behind a diffuser) that glows when tracking and pulses during the countdown. **No laser pointer**, because it would be aimed at faces
- **Side panels that open** when armed (small RC servos, a good use for the micro servos) to reveal the launcher muzzle, and close again on cancel / cooldown. **Deferred to a later version** (agreed): v1 shell keeps space for the servos and hinge points so they can be added without a redesign
- Launcher muzzle exits the front of the body. Hopper (spiral) hidden inside the body
- Kinect + C930 sit on the **base below the turret**, not in the capsule (the Kinect is ~28 cm wide and wouldn't fit the look)

Styling constraints: a capsule body that pans and tilts means the launcher, feeder and hopper must fit **inside the shell**, so the shell size is set by the mechanism, not the other way round. The K2 Plus's 350 mm build volume means each shell half can be printed in one piece. Joints are M3 screws into nut traps. White PETG or PLA, sanded and painted if a glossy finish is wanted. With the **CFS** (confirmed), grey accent panels and the red-eye diffuser can be printed in colour directly, so little or no painting is needed.

## 8. Key risks & unknowns

| # | Risk | Why it matters | Mitigation / test |
|---|---|---|---|
| R1 | **Exit-speed consistency** | At 3 m on a lob, a 1% speed error moves the landing point ~60 mm, much more than aiming error. **This is the crux of the project.** | Closed-loop flywheels, heavy wheels, chronograph, early launcher test rig |
| R2 | Malteser size/shape variation | Jams, inconsistent grip | Measure samples; adjustable gap; escapement design |
| R3 | Chocolate damage / melting on wheels | Mess, hygiene, changing grip over time | Wheel material tests; keep the motors from heating the wheels; cleanable parts |
| R4 | Pose model speed on Pi 5 | Laggy targeting | Benchmark early; fall back to the Mac |
| R5 | Depth noise at the mouth | Range error | Average over frames; use face size as a cross-check |
| R6 | Person moves after firing (~1 s flight) | Miss | Countdown + "stand still" cue; fire only when the head is steady |
| R7 | Safety | Hitting eyes, choking | SR-1…SR-6 |

## 9. Open questions for Peter

1. ~~Typical distance~~: **2.5 m**. ~~Mounting~~: **on a desk** (answered)
2. ~~One person or a group?~~ **Possibly several in view** (answered)
3. ~~Standalone?~~ **Pi 5 standalone** (answered)
4. ~~Wait for open mouth?~~ **No: beep + countdown, both hands up cancels** (answered)
5. ~~Feedback style?~~ **Portal-turret-style double beep for now** (answered). Voice lines possible later
6. ~~Look and feel?~~ **Portal-turret-inspired**. ~~Side panels?~~ **Later** (answered). Still open: any size limit on the desk?
7. ~~Hopper capacity?~~ **20** (answered)
8. **Budget** for extra parts (drivers, bearings, sensors, PSU)?
9. ~~DC motor type?~~ **HP CB760-60030** (answered). Motor drivers: **L298N modules** (answered). Quantity: **2** (answered). Suggest buying a spare.
10. Web UI: which devices will you mainly view it on (Mac, phone, both)? Any **frontend framework** preference, or plain HTML/JS to start?
11. Web UI: **home network only**, or remote access needed? Is a simple password wanted?
12. ~~Manual fire?~~ **Yes, fire any time in manual mode** (answered)
13. ~~Rod diameters / bearing fit / M3 sizes~~ (answered). M3 nuts: plain + nyloc, measured. Bearings: 608, 22 × 7 mm, confirmed (all answered)
15. ~~Standing or seated?~~ **Standing** (answered)
16. ~~Desk layout?~~ **Front edge of desk facing the room; monitor/lamp nearby** (answered)
14. ~~C930 mounting?~~ **In line above/below the Kinect RGB lens to reduce parallax** (answered)
17. **Speaker**: I²S amp + speaker vs USB speaker. *Decide later* (agreed)
19. **Pi 5 + ESP32 split** (D-004): Peter questioned the need for the ESP32. Reasons and a Pi-only alternative are in §7.1. **Peter undecided.** This doesn't block the next steps: Phase 2 (vision on the Pi) doesn't depend on it, and it can be decided before the Phase 1 test rig is wired
21. ~~Motor power supply?~~ **Both 12 V and 24 V available** (answered). 24 V = **60 W** (answered, enough). Flywheel supply = **USB-C PD trigger board (5/9/12/15/20 V) + Apple ~96 W adapter**: use **15 V** (option A). Still to do: confirm 15 V with a multimeter
22. ~~IR sensor model?~~ **FC-51** (answered)
23. ~~CAD tool?~~ **Fusion 360 primary, SolidCraft fallback** (answered)
24. ~~Fixed 60° barrel?~~ **No, keep tilt** (answered). **Concept v2 (§7.6a)**: approve the hollow-pivot feed and the spiral hopper as drawn?
25. **Flywheel drive: undecided.** (a) 8 mm axle in two 608s + **flexible (Oldham) coupler** to the motor: bearings take the squeeze/imbalance loads, the motor only supplies torque, longer motor life, heavier wheel = steadier speed (current recommendation). Or (b) **direct drive**: wheel on the 2 mm motor shaft, no axle/bearings/coupler; far simpler, but the motor bushings take all the load and the wheel must be light. Note: the model's current solid coupler is a placeholder. A rigid coupler plus two 608s would over-constrain the shaft (3 supports in line), so it must not be built as drawn. Needed to decide: motor shaft length, pinion size/teeth (removable?), mounting holes. Could be settled by bench-testing both
26. **Escapement drive (idea to keep):** 9 g servo (baseline) or the **CB605-60043 worm + encoder motor** with a printed worm wheel (see §7.6). To decide later. Needs: worm 10-thread length, number of starts, motor voltage, encoder wiring
20. **Spiral hopper** (D-014): not yet approved. What would Peter like changed?
18. ~~3D printer?~~ **Creality K2 Plus** (answered). **CFS: yes**. **Almost any colour in PLA/PETG** (answered). Still open: **TPU** available?

## 10. Proposed plan (for approval, nothing started)

| Phase | Goal | Exit criterion |
|---|---|---|
| 0 | Measure Maltesers (mass, size, squeeze) | Design inputs table filled |
| 1 | **Launcher test rig**: flywheels + feeder + chronograph on a fixed stand | Exit-speed spread ≤1% over 20 shots, no jams, chocolate intact |
| 2 | **Vision prototype + backend skeleton** on the Pi (Kinect, pose, mouth 3D, wave, basic web UI with live view and overlays) | Reliable wave detection; mouth position stable to ±20 mm at 2.5 m; live view in the browser |
| 3 | Pan/tilt mechanism + homing | Repeatable pointing to ±0.1° |
| 4 | Integration + ballistic calibration | Meets NFR-1 |
| 5 | Enclosure, polish, safety review | Signed-off safety checklist |

Phases 1 and 2 are independent and can run in parallel. Phase 1 is first priority because of R1.

## 11. Decision log

| ID | Date | Decision | Reason |
|---|---|---|---|
| D-001 | 18 Dec 2026 | Keep docs as Markdown in `~/Documents/ChocTurret` | Lives alongside future CAD and code |
| D-002 | 18 Dec 2026 | **Approved:** Kinect V1 + 2D pose model + depth lookup (not NITE skeleton) | NITE is closed-source x86 and won't run on Pi 5 / Apple silicon |
| D-003 | 18 Dec 2026 | **Approved:** twin-flywheel launcher, catapult as plan B | Exit speed largely independent of ball mass |
| D-004 | 18 Dec 2026 | Proposed: Pi 5 (decide) + ESP32 (act + safety) split | Real-time motor control and safety independent of Linux. *Not yet approved: to discuss* |
| D-005 | 18 Dec 2026 | **Agreed:** listed hardware is a pool, not a bill of materials | Peter: use what fits |
| D-006 | 18 Dec 2026 | **Agreed:** Python backend + web UI. Kinect is the main view, C930 auxiliary/fused | Peter's requirement |
| D-007 | 18 Dec 2026 | Proposed: FastAPI + WebSocket + MJPEG; vision in a separate process | Simple, well-supported, keeps the UI from stalling targeting. *Pending approval* |
| D-008 | 18 Dec 2026 | **Agreed:** Pi 5 runs standalone; typical range 2.5 m | Peter's answers |
| D-009 | 18 Dec 2026 | **Agreed:** fire sequence = wave → beep → countdown → fire; both hands up cancels. No open-mouth detection | Peter's answer |
| D-010 | 18 Dec 2026 | **Agreed:** UI has manual mode with projected trajectory / landing point and a Fire button (fire any time, arm switch + limits still apply) | Peter's answers |
| D-011 | 18 Dec 2026 | **Agreed:** desk-mounted; multiple people may be in view → target lock on the waver, abort on ambiguity, clear-line-of-fire check | Peter's answers |
| D-012 | 18 Dec 2026 | **Agreed:** targets are standing adults; turret at the front edge of the desk facing the room; bearings are 608 (8 × 22 × 7 mm) | Peter's answers |
| D-014 | 18 Dec 2026 | **Agreed:** Portal-turret-inspired look; 20-ball hopper; C930 in line with the Kinect RGB lens. Proposed: spiral hopper inside the body | Peter's answers. *Hopper shape not yet approved: to discuss* |
| D-017 | 18 Dec 2026 | **Agreed:** opening side panels deferred to later, but the v1 shell leaves room for them (servo space, hinge points) | Peter's answer |
| D-018 | 18 Dec 2026 | Filament: almost any colour of PLA/PETG on hand. TPU unconfirmed. Speaker: decide later | Peter's answers |
| D-019 | 18 Dec 2026 | On hand: TMC2209s, GT2 belts (printed pulleys), 2 micro switches (homing), 1 IR proximity sensor, 1 × 9 g servo, Kinect PSU. Pi 3B not used (too slow) | Peter's inventory |
| D-020 | 18 Dec 2026 | Proposed: printed turntable using 608 bearings instead of a lazy-susan bearing | No lazy susan on hand; uses existing parts. *Pending approval* |
| D-021 | 18 Dec 2026 | Proposed power plan: 24 V steppers, 12 V flywheels, 5 V buck for logic/servos, Pi and Kinect on their own supplies, e-stop on motor rails | Both supplies on hand. *Pending approval + supply ratings* |
| D-022 | 18 Dec 2026 | FC-51 used as ball-present sensor in the feeder cradle | Peter's sensor. Needs a detection test on real Maltesers |
| D-025 | 18 Dec 2026 | ~~Proposed: fixed 60° barrel, no tilt axis~~ **Rejected**: keep tilt | Peter: tilt should help accuracy |
| D-026 | 18 Dec 2026 | Proposed: concept v2 (§7.6a). Hopper upright on the pan stage, fed into the breech through a **hollow tilt pivot**; tilt by NEMA17 + belt sector, 35–75° | Keeps tilt without tipping the hopper. *Pending approval* |
| D-027 | 18 Dec 2026 | Proposed: firing section v1 (§7.6b). Side-by-side flywheels close to the breech; swinging-arm pusher on a standard servo through a slot in the barrel floor | Arm would hit a lower wheel in the top/bottom layout; short push; better tilt balance. *Pending review* |
| D-024 | 18 Dec 2026 | **Agreed:** Fusion 360 is the primary CAD tool; SolidCraft is the fallback and for gears if useful | Peter's choice |
| D-037 | 21 Dec 2026 | **'acquired' now means a person was spotted**: it plays when someone is first seen or comes back after >2 s out of view, only when ARMED and not mid-countdown, at most every 20 s per person and 3 s apart overall (arrivals during the gap are queued). The wave that starts a countdown now plays a new **`wave`** sound (double beep by default) | Peter's request: matches how Portal turrets talk when they spot you |
| D-036 | 21 Dec 2026 | **Sound packs:** each event (arm, disarm, acquired, tick, fire, cancel, lost, searching, snap, error) plays a random clip from `sounds/<event>/`, falling back to the synthesised beeps. New events: `lost` (target walked away mid-countdown) and `searching` (armed, nobody in view 20 s, at most every 45 s). Peter can drop in clips he downloads himself, e.g. from the Portal wiki's turret voice lines; the folder is git-ignored so they stay on his Mac | Peter wants the real Portal turret lines. They're Valve's audio (the wiki's CC BY licence covers its text, not the game sounds), so Claude doesn't fetch or commit them. Updates FR-9a: the original-sounds rule now applies to anything committed or shared |
| D-035 | 21 Dec 2026 | **Kinect start/stop changed (replaces the reset-on-quit part of D-033):** start = retry the open up to 4× with 1.5 s pauses, then USB reset + wait for macOS to re-detect it + 3 more tries; quit = plain release, **no USB reset**. Web UI server also times out a stuck start (50 s) and watches for frames stopping (4 s), and tells you on the page | First web UI run on the real Kinect: first open failed with `send_cmd: Bad cmd 04 != 16` (stale reply), and the immediate reset made the Kinect vanish for a few seconds (`Invalid index [0]`), while a plain second open (freenect-glview) worked. An earlier run died with isochronous errors after a reset-on-quit, so the reset looks more harmful than helpful |
| D-034 | 21 Dec 2026 | **Web UI v1 built** (`software/server/`): FastAPI + Uvicorn, MJPEG video, one WebSocket (state out at 15 Hz, commands in), plain HTML/JS page in a Portal-style look. Live view with canvas overlays (skeletons, mouth, WAVE/CANCEL, target reticle, **predicted path projected onto the camera image**), depth/blend views, radar, side-view trajectory, fire control, status, people, event log, shot log (catch/miss, CSV), settings (countdown, cooldown, speed cap), Kinect tilt, webcam toggle, snapshot, SHUT DOWN. Fire state machine: IDLE → ACQUIRED (double beep) → COUNTDOWN → FIRING → COOLDOWN, with CANCELLED on hands up / target lost >0.6 s / no shot / UI cancel / disarm. AUTO (wave) and MANUAL (click a person or point, FIRE twice to confirm). ARM switch in the UI for now. **Turret hardware simulated** (`SimTurret`); `--sim` mode simulates the Kinect + two people for testing without hardware. Sounds synthesised in the browser for now | Implements UI-1…UI-6, UI-8, UI-9 and FR-3a/3b in software. Vision runs in a thread in the server process for now (D-007 proposed a separate process; revisit if the UI ever stalls targeting). ARM must move to the physical switch on the ESP32 when hardware exists (SR-7). Settings not persisted yet; UI-7 calibration and UI-11 clips still to do |
| D-033 | 21 Dec 2026 | **Kinect USB reset**: all Kinect scripts USB-reset the Kinect after releasing it on quit, and if it doesn't answer at start they reset it and retry (`software/kinect/kinect_reset.py`, also runnable by hand / VS Code) | On macOS the Kinect often wouldn't restart after a clean quit without unplugging (D-030 lesson) |
| D-032 | 21 Dec 2026 | **Trajectory solver** (`software/ballistics/ballistics.py`): drag model (2 g, Ø20 mm, Cd 0.47; k ≈ 0.044 /m), vectorised search over tilt 35–75° × speed ≤ 9 m/s, picks the **lowest-speed shot arriving ≥ 30° descending**. Typical results: 2.5 m → tilt ~47°, ~5.4 m/s, 0.7 s flight, arrives ~43° down. ~15–20 ms per solve. Pose test shows target (latest waver, else nearest), turret aim line + pan on the radar, and a side view of the arc | Turret pivot offset (0.15 m right, 0.12 m up), muzzle length and ball constants are placeholders until measured. Min-speed policy gives ~45–50° lobs; can be biased higher if catches prove easier |
| D-031 | 21 Dec 2026 | Pose test now has a **top-down radar view**: each person's bearing (angle from the Kinect centre line, + = right) and distance, plus elevation readout; positions from the mouth (chest fallback), smoothed. Peter: "looks good". Webcam (Logi C920e) deferred: 640×480 only via OpenCV on the Mac, revisit on the Pi | Foundation for aiming: these angles convert to turret pan/tilt once the turret-to-Kinect offset is calibrated |
| D-030 | 21 Dec 2026 | **Milestone:** pose detection prototype running on the Mac with the Kinect (MediaPipe Pose Landmarker 1.5.0, "full" model, up to 4 people). Peter's test: **30 fps**, skeleton, left-hand wave, cancel and mouth distance all working ("looks good"). Not yet checked: distance against a tape measure, two people in view. Code: `software/vision/pose_test.py` | First piece of Phase 2 (vision). Lesson: the Kinect V1 can get stuck on macOS (`send_cmd ... control transfer failed`) after an unclean stop; recovery steps are in `software/kinect/README.md` |
| D-029 | 21 Dec 2026 | **Milestone:** Kinect V1 working on the Mac from Python. Colour + depth streams confirmed by Peter. Stack: Homebrew libfreenect 0.7.0 + libfreenect's own Python 3 wrapper built into `.venv` (Python 3.13, Cython 3.3.2, NumPy 2.5, OpenCV 5.1). Setup: `software/kinect/setup_mac.sh`; test: `software/kinect/kinect_test.py` | Confirms D-002 sensing route on real hardware. The same driver works on the Pi 5 (Linux) |
| D-028 | 18 Dec 2026 | Flywheel supply: Peter's USB-C PD trigger board supports **15 V**, so set it to 15 V → L298N, with a firmware PWM cap (≤12 V average at the motor). No new trigger board needed | Supersedes the earlier note that this board was 5/9/12 V only. *Pending multimeter check* |
| D-023 | 18 Dec 2026 | Flywheel rail from a USB-C PD trigger board + Apple adapter (Peter). Proposed: request 15 V and rely on the L298N drop + a firmware PWM cap, unless a multimeter test shows real 12 V. 5 V logic moved to a buck from 24 V | Apple adapters generally lack the 12 V PD level. *Pending adapter test* |
| D-015 | 18 Dec 2026 | Proposed: HP CB760-60030 motors as flywheel drives, wheels on 8 mm axles in 608 bearings (belt/gear drive), own speed sensors. Bench-test first | Motors on hand; modest RPM needed. *Pending approval + bench test* |
| D-016 | 18 Dec 2026 | **Agreed:** printer is a Creality K2 Plus (350 mm³), so shell halves print in one piece | Peter's answer |
| D-013 | 18 Dec 2026 | **Agreed:** Portal-turret-style double beep (original synthesised sounds). Proposed: I²S amp + small speaker on the Pi 5 | Peter's answer. Pi 5 has no analogue audio out. *Speaker hardware pending approval* |

## References

- Maltesers product description (milk chocolate with honeycombed centre, 37 g bag): https://fooddatasheets.hscni.net/download/538/1552091-confectionery-crisps-biscuits-and-gluten-free-snacks/56733/1552091_adt000032_maltesers_chocolate_bag_37g.pdf
- libfreenect (open-source Kinect V1 driver): https://github.com/OpenKinect/libfreenect
- Kinect pose tracking on Linux in 2025 (NITE closed-source / no ARM port; 12 V supply): https://smbct.github.io/blog/kinect_tracking
