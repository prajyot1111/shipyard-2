#!/usr/bin/env bash
# Connects this computer to your Claude, so it can set Shipyard up for you. Run it yourself, once:
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/prajyot1111/shipyard-2/main/start.sh)
#
# It checks for git and Claude Code (and offers to install Claude Code), signs you in, downloads Shipyard to
# ~/shipyard-2, and opens a session there that your Claude can reach. It changes nothing else.
set -euo pipefail

FOLDER="${SHIPYARD_FOLDER:-$HOME/shipyard-2}"
FROM="${SHIPYARD_FROM:-https://github.com/prajyot1111/shipyard-2}"
NEEDS="2.1.348" # the Claude Code it was checked with

say() { printf '\n%s\n' "$*"; }
stop() { say "$*"; exit 1; }
yes() { printf '%s [Y/n] ' "$1"; read -r answer; case "$answer" in [nN]*) return 1 ;; esac; }
older() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -t. -k1,1n -k2,2n -k3,3n | head -1)" = "$1" ]; }

[ -t 0 ] || stop 'Run it as: bash <(curl -fsSL https://raw.githubusercontent.com/prajyot1111/shipyard-2/main/start.sh)'
case "$(uname)" in
  Darwin | Linux) ;;
  *) stop "Shipyard runs on a Mac or Linux. On Windows, open WSL (Ubuntu) and run this there." ;;
esac

if grep -qi microsoft /proc/version 2>/dev/null && [ ! -d /run/systemd/system ]; then
  stop "Windows needs one setting first. Run this here, with your password:

    printf '[boot]\\nsystemd=true\\n' | sudo tee -a /etc/wsl.conf

Then run this in PowerShell: wsl --shutdown
Open Ubuntu again and run this again."
fi

git --version >/dev/null 2>&1 || stop "git is missing. On a Mac, accept the developer tools it is offering now, or run: xcode-select --install
On Linux: sudo apt install git, or your system's way. Then run this again."

export PATH="$HOME/.local/bin:$PATH"
if ! command -v claude >/dev/null; then
  yes "Claude Code is not installed. Install it from claude.ai now?" || stop "Shipyard needs Claude Code: https://code.claude.com/docs/en/setup"
  curl -fsSL https://claude.ai/install.sh | bash
  command -v claude >/dev/null || stop "Claude Code was installed, but this terminal cannot find it. Open a new one and run this again."
fi
have="$(claude --version | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
if older "${have:-0.0.0}" "$NEEDS"; then
  yes "Claude Code $have is older than $NEEDS. Update it?" && claude update
fi

claude auth status 2>/dev/null | grep -q '"loggedIn": *true' || {
  say "Sign in with your Claude subscription. A browser opens."
  claude auth login
}

if [ -d "$FOLDER/.git" ]; then
  say "Shipyard is in $FOLDER already."
else
  git clone --quiet "$FROM" "$FOLDER"
  say "Shipyard is in $FOLDER."
fi
cd "$FOLDER"

say "Last part. Claude Code may ask two things: whether you trust this folder, and whether to turn on Remote Control.
Both are needed. If it says your organization has not enabled Remote Control, an owner of your Claude team has to.

Then leave this window open and tell your Claude:

    My computer is connected. The session is called \"Shipyard setup\". Carry on with SETUP.md.

It does the rest, and says when you can close this window. If it goes quiet, it may be waiting for your yes to a
command: open \"Shipyard setup\" in the Claude app, or at claude.ai/code, and answer there."
exec claude remote-control --name "Shipyard setup"
