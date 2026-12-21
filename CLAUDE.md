# ChocTurret: working notes for Claude

Standing instructions from Peter for any work in this repo.

## Always add a VS Code run config

**Anything we might want to run gets an entry in the VS Code Run and Debug list**: scripts, tests, tools, setup scripts and servers (one entry per useful mode, e.g. `--sim`).

- Edit the templates in `software/vscode/` (`launch.json`, plus `tasks.json` where useful), not `.vscode/` directly (Claude's remote tools can't write there). Peter copies them in with `cp software/vscode/*.json .vscode/`, so remind him to do that whenever they change.
- Python scripts: `"type": "debugpy"`, `"python": "${workspaceFolder}/.venv/bin/python"`, `"cwd": "${workspaceFolder}"`, `"console": "integratedTerminal"`.
- Shell scripts: `"type": "node-terminal"` with `"command"` (VS Code's built-in JavaScript debugger runs it in a terminal).
- Name entries `Area: what it does`, e.g. `Web UI: server (simulation)`.

## Other conventions

- **Docs:** `ChocTurret_Requirements_and_Design.md` is the master doc (requirements, design, decision log D-xxx newest first, open questions). `Components_Catalog.md` is the parts Peter has (he adds to it). Keep both up to date.
- **Git:** commit each change with a descriptive message, as Peter Rasmussen <cprasmussen@hotmail.com> (set repo-local).
- **Kinect (macOS):** anything that opens the Kinect must release it with `kinect_reset.release_kinect()` on exit and start it with `start_kinect()` (see `software/kinect/`). Otherwise it gets stuck and needs unplugging.
- **Hardware:** discuss designs with Peter before anything is built. Fusion 360 is the main CAD tool (SolidCraft as a fallback). Don't save Fusion documents unless asked.
