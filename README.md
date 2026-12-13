# Phantom Apex City IDE

Citizen IDE space. Open in GitHub Codespaces for the fast machine (2 cores / 8 GB): terminal defaults to PowerShell, Python 3.12, git, full VS Code.

Render free deployment (slow apartment, always-there address): https://phantom-apex-ide.onrender.com

## Phantom Apex OS display

Install the library: `python3 -m pip install ./phantom-apex-lib`

In code:

```python
from phantom_apex import City
city = City()
city.display("central")
```

Or run `phantom-apex status`. VS Code tasks are under Terminal > Run Task (`apex: install phantom_apex library`, `city: status (central)`).
