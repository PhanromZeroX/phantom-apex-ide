FROM codercom/code-server:latest
USER root
# PowerShell (pwsh) - official linux tarball, arch-detected
ARG PWSH_VERSION=7.6.6
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates python3 python3-venv \
 && ARCH=$(dpkg --print-architecture) \
 && case "$ARCH" in amd64) PARCH=x64;; arm64) PARCH=arm64;; *) PARCH=x64;; esac \
 && curl -fsSL "https://github.com/PowerShell/PowerShell/releases/download/v${PWSH_VERSION}/powershell-${PWSH_VERSION}-linux-${PARCH}.tar.gz" -o /tmp/pwsh.tar.gz \
 && mkdir -p /opt/microsoft/powershell/7 && tar xzf /tmp/pwsh.tar.gz -C /opt/microsoft/powershell/7 \
 && chmod +x /opt/microsoft/powershell/7/pwsh && ln -sf /opt/microsoft/powershell/7/pwsh /usr/local/bin/pwsh \
 && rm -rf /tmp/pwsh.tar.gz /var/lib/apt/lists/*
ENV DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1
USER coder
RUN mkdir -p /home/coder/.local/share/code-server/User /home/coder/workspace/phantom-apex-city \
 && printf '%s\n' '{"terminal.integrated.defaultProfile.linux":"PowerShell","terminal.integrated.profiles.linux":{"PowerShell":{"path":"/usr/local/bin/pwsh"},"bash":{"path":"/bin/bash"}}}' > /home/coder/.local/share/code-server/User/settings.json \
 && printf '%s\n' '# Phantom Apex City IDE' '' 'Citizen IDE space. Terminal defaults to PowerShell.' > /home/coder/workspace/phantom-apex-city/README.md
EXPOSE 8080
CMD ["code-server","--bind-addr","0.0.0.0:8080","--auth","password","/home/coder/workspace"]
