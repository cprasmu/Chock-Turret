# ChocTurret sounds

Put your own sound clips here: one folder per event, any number of files (`.wav`, `.mp3`, `.ogg`, `.m4a`, `.aac`, `.flac`). The web UI plays a random one each time, avoiding the same clip twice in a row. An event with an empty folder plays the built-in synthesised beep.

**These files are kept out of git** (see `.gitignore`), so clips you download stay on this computer and are never pushed anywhere.

After adding files, click **RELOAD** under Sounds in the Settings panel (or reload the page). Sound plays in the browser after you click **SOUND OFF** to turn it on.

| Folder | When it plays | Suggested section on the [Portal wiki turret voice lines page](https://theportalwiki.com/wiki/Turret_voice_lines) |
|---|---|---|
| `arm/` | ARM switched on | Turrets Deploying |
| `disarm/` | ARM switched off | Turret Deactivation |
| `acquired/` | a person is first seen, or comes back after more than 2 s out of view (only when armed; at most every 20 s per person, 3 s apart overall) | Turret Found its Target |
| `wave/` | a wave starts the countdown | Turrets Deploying, or leave empty for the double beep |
| `tick/` | each countdown second (keep these very short) | Turret Sound effects (or leave empty for beeps) |
| `fire/` | firing | Turret fire / Turret Sound effects |
| `cancel/` | countdown cancelled (both hands up, CANCEL button, no shot) | Turret Lost its Target |
| `lost/` | someone who was in view for at least 1 s has left for more than 2 s (only when armed; at most every 20 s per person, 3 s apart from other spotted/lost lines), or the target walked out of view during the countdown | Turret Lost its Target |
| `searching/` | armed, nobody in view for 20 s (repeats at most every 45 s) | Turrets Searching |
| `snap/` | snapshot saved | (a camera click) |
| `error/` | something was refused, e.g. FIRE while disarmed | Turret Sound effects |

The countdown starts 0.8 s after the "wave" sound, so a long clip there will overlap the first tick. Short clips work best.

When the turret has its own speaker (on the Pi), it will play from these same folders.
