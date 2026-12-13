# Phantom Apex OS — IDE pack

Prepackaged CLI instructions so the IDEs Kaream uses (VS Code,
GitHub Codespaces, Render code-server) handle the city displays
and commands out of the box. Drop-in files only — nothing here
pushes or modifies any repo by itself.

## Install (one time, in the IDE terminal)

PowerShell (Kaream's default terminal):

```powershell
./level6/city/ide-pack/install_apex_cli.ps1
```

bash:

```bash
bash level6/city/ide-pack/install_apex_cli.sh
```

Both put a `city` command on your user PATH and set
`APEX_CITY_DIR` so it works from any folder. Open a new terminal
after installing.

## Commands

```text
city status          central display (intelligence + systems + alerts)
city left            citizens detailed cards
city right           network & systems (Kernel/AIOS detailed)
city ghost           Ghost City what-if (copy-only, real state untouched)
city compress        compression lesson-picking + anomaly scan
city workspace       Global Workspace spotlight round
city counterfactual  ledger what-if (remove an entry, see deltas)
city delta           Delta Engine aggregates vs full recompute
city ticket          one real paid citizen ticket (see --help flags)
city update ideas-pack   install idea systems generation
city rollback        hash-exact rollback one generation
city functions       custom functions through the network door
```

Add `--no-color` for plain text. State auto-loads on boot and
auto-saves on shutdown; displays always show live data.

## VS Code / Codespaces / code-server

- `.vscode/tasks.json` — run displays/tests from
  Terminal → Run Task (`city: status (central)`, etc.).
  Paths assume the workspace root contains `level6/city/`;
  adjust `${workspaceFolder}` prefix if your root differs.
- `.vscode/settings.json` — PowerShell default terminal,
  `APEX_OS_STATE` pointing at the permanent-home state file.
- `.devcontainer/devcontainer.json` — Codespaces: Python 3.12,
  post-create runs the bash installer, PowerShell + Python
  extensions.

Copy `.vscode/` (and `.devcontainer/` for Codespaces) to your
workspace root to activate. Render code-server uses the same
`.vscode/` files; run the bash installer in its terminal.

## Honest limits

In-process runtime, no socket listener; ticket money lives on
the tenant ledger beside the state file; function code is
re-registered by its owner after restart (announced, never
silent). No training, no checkpoints, no mutation.

## Python library (displays in code output)

```bash
python3 -m pip install ./level6/city/phantom-apex-lib
```

```python
from phantom_apex import City
city = City()
city.display("central")   # neon display right in code output
print(city.status())
```

Console script: `phantom-apex status|left|right` (read-only).
Ghost→Factory paid job: `city ticket --tool ghost_factory
--payer checker --worker phantom --price 10`.
