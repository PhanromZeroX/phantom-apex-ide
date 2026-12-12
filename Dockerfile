# Phantom Apex City IDE — code-server + PowerShell, tuned for Render free (512MB)
# Tools kept: full VS Code workbench, PowerShell (default terminal), Python3+venv,
# git, ripgrep, jq, curl/wget. Speed comes from cutting background work
# (telemetry, update checks, extension auto-update, file-watcher/search noise),
# NOT from removing features.
FROM codercom/code-server:latest
USER root

ARG PWSH_VERSION=7.6.6
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      curl wget ca-certificates git jq ripgrep python3 python3-venv python3-pip \
 && ARCH=$(dpkg --print-architecture) \
 && case "$ARCH" in amd64) PARCH=x64;; arm64) PARCH=arm64;; *) PARCH=x64;; esac \
 && curl -fsSL "https://github.com/PowerShell/PowerShell/releases/download/v${PWSH_VERSION}/powershell-${PWSH_VERSION}-linux-${PARCH}.tar.gz" -o /tmp/pwsh.tar.gz \
 && mkdir -p /opt/microsoft/powershell/7 \
 && tar xzf /tmp/pwsh.tar.gz -C /opt/microsoft/powershell/7 \
 && chmod +x /opt/microsoft/powershell/7/pwsh \
 && ln -sf /opt/microsoft/powershell/7/pwsh /usr/local/bin/pwsh \
 && rm -rf /tmp/pwsh.tar.gz /var/lib/apt/lists/* /root/.cache

# 512MB tuning: cap V8 heap so GC runs before OOM-kill, limit glibc arenas,
# no telemetry/update phone-home, invariant globalization keeps pwsh lean.
ENV DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 \
    NODE_OPTIONS=--max-old-space-size=320 \
    MALLOC_ARENA_MAX=2 \
    CODE_SERVER_DISABLE_TELEMETRY=1

USER coder
RUN mkdir -p /home/coder/.local/share/code-server/User /home/coder/workspace/phantom-apex-city \
 && cat > /home/coder/.local/share/code-server/User/settings.json <<'JSON'
{
  "terminal.integrated.defaultProfile.linux": "PowerShell",
  "terminal.integrated.profiles.linux": {
    "PowerShell": { "path": "/usr/local/bin/pwsh" },
    "bash": { "path": "/bin/bash" }
  },
  "terminal.integrated.gpuAcceleration": "off",
  "telemetry.telemetryLevel": "off",
  "update.mode": "none",
  "extensions.autoUpdate": false,
  "extensions.autoCheckUpdates": false,
  "security.workspace.trust.enabled": false,
  "workbench.startupEditor": "none",
  "workbench.reduceMotion": "on",
  "editor.smoothScrolling": false,
  "editor.cursorSmoothCaretAnimation": "off",
  "files.watcherExclude": {
    "**/.git/objects/**": true,
    "**/.git/subtree-cache/**": true,
    "**/node_modules/**": true,
    "**/__pycache__/**": true,
    "**/.venv/**": true
  },
  "search.exclude": {
    "**/node_modules": true,
    "**/__pycache__": true,
    "**/.venv": true
  },
  "search.followSymlinks": false,
  "git.autofetch": false,
  "git.openRepositoryInParentFolders": "never"
}
JSON
RUN printf '%s\n' '# Phantom Apex City IDE' '' 'Citizen IDE space. Terminal defaults to PowerShell.' \
      > /home/coder/workspace/phantom-apex-city/README.md

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT:-8080}/login" >/dev/null || exit 1

# Render injects $PORT; 8080 fallback for local runs.
CMD ["sh","-c","exec code-server --bind-addr 0.0.0.0:${PORT:-8080} --auth password --disable-telemetry --disable-update-check /home/coder/workspace"]
