#!/usr/bin/env bash
# Build a release tarball of the native Red Lite binaries for Apple Silicon (arm64 macOS).
#
#   scripts/package_release.sh [--out DIR] [--mcpu CPU] [--no-build]
#
# The binaries are rebuilt from the current checkout into a staging directory (the development
# build in .deps/redmetal is not touched) with -mcpu=apple-m1 by default, so the tarball does not
# depend on instructions newer than the first Apple Silicon generation (the development build uses
# -mcpu=native). The Metal kernels are compiled from source at run time on the target GPU.
# Output (default DIR = dist/):
#   redlite-<version>-macos-arm64.tar.gz          bin/redlite-generate, bin/redlite-server, bin/redlite-engine,
#                                                 bin/redlite-qwen4, bin/redlite-qwen4-server (Qwen4-35B-A3B),
#                                                 bin/redlite (the launcher's command, Python 3.10 or later),
#                                                 python/redlite (the launcher), python/integrations/claude-code/
#                                                 redlite-worker (the skill `redlite setup-claude-code` installs),
#                                                 INSTALL.md, LICENSE, NOTICE.md, VERSION, BUILDINFO
#   redlite-<version>-macos-arm64.tar.gz.sha256   `shasum -a 256` line, checked with `shasum -a 256 -c`
# The model files are never packaged, and neither is the llama.cpp `redlite serve --qwen4` runs without --native
# (third-party, at its own pin: scripts/bootstrap_qwen4.sh; an installed copy finds it through REDLITE_QWEN4_LLAMA_SERVER).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUTDIR="$ROOT/dist"; MCPU="apple-m1"; BUILD=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --out) OUTDIR="$2"; shift 2;;
    --mcpu) MCPU="$2"; shift 2;;
    --no-build) BUILD=0; shift;;
    -h|--help) sed -n '2,17p' "$0"; exit 0;;
    *) echo "unknown option $1" >&2; exit 2;;
  esac
done
if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "package_release.sh builds the Metal runtime: it needs an Apple Silicon Mac" >&2
  exit 2
fi

# without it clang targets the SDK of the build machine and the binaries refuse to start on older macOS
export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-14.0}"
VERSION="$(tr -d '[:space:]' <"$ROOT/VERSION")"
NAME="redlite-$VERSION-macos-arm64"
STAGE="$ROOT/.deps/package/$NAME"
BUILD_DIR="$ROOT/.deps/package/build"
rm -rf "$STAGE"
mkdir -p "$STAGE/bin" "$BUILD_DIR" "$OUTDIR"

if [[ "$BUILD" == 1 ]]; then
  echo "== building with -mcpu=$MCPU, macOS >= $MACOSX_DEPLOYMENT_TARGET, into $BUILD_DIR =="
  REDLITE_MCPU="$MCPU" REDLITE_BUILD_OUT="$BUILD_DIR" bash "$ROOT/scripts/build_engine.sh"
  REDLITE_MCPU="$MCPU" REDLITE_BUILD_OUT="$BUILD_DIR" bash "$ROOT/scripts/build_server.sh"
  REDLITE_MCPU="$MCPU" REDLITE_BUILD_OUT="$BUILD_DIR" bash "$ROOT/scripts/build_qwen4.sh"          # also runs its selftests
  REDLITE_MCPU="$MCPU" REDLITE_BUILD_OUT="$BUILD_DIR" bash "$ROOT/scripts/build_qwen4_server.sh"
fi
for b in redlite-generate redlite-server redlite-engine redlite-qwen4 redlite-qwen4-server; do
  [[ -x "$BUILD_DIR/$b" ]] || { echo "missing $BUILD_DIR/$b (run without --no-build)" >&2; exit 1; }
  cp "$BUILD_DIR/$b" "$STAGE/bin/$b"
done
"$STAGE/bin/redlite-generate" --help >/dev/null
"$STAGE/bin/redlite-server" --help >/dev/null
"$STAGE/bin/redlite-qwen4-server" --help >/dev/null
# build_qwen4.sh has just run this selftest on the same file: only binaries of an earlier build are tried again
[[ "$BUILD" == 1 ]] || "$STAGE/bin/redlite-qwen4" selftest >/dev/null

# I1: the `redlite` command of the tarball. It finds its files next to itself, so a symbolic link to it works.
cat >"$STAGE/bin/redlite" <<'EOF'
#!/bin/sh
# Red Lite's launcher from the release tarball: ../python with the engines next to this file.
set -eu
self=$0
while [ -L "$self" ]; do
  link=$(readlink "$self")
  case "$link" in
    /*) self=$link;;
    *) self=$(dirname -- "$self")/$link;;
  esac
done
ROOT=$(CDPATH= cd -P -- "$(dirname -- "$self")/.." && pwd)
export PATH="$ROOT/bin:$PATH"   # the engines of this version, not ones copied elsewhere
# python3 last: /usr/bin/python3 can be the stub that offers to install developer tools
for name in python3.14 python3.13 python3.12 python3.11 python3.10 python3.15 python3; do
  for python in "$(command -v "$name" || true)" "$(PATH=${REDLITE_PYTHON_DIRS:-/opt/homebrew/bin}; command -v "$name" || true)"; do
    if [ -n "$python" ] && "$python" -I -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
      export PYTHONPATH="$ROOT/python${PYTHONPATH:+:$PYTHONPATH}"
      # as bin/redlite of a checkout: -I and no -m, so nothing is imported from the current folder
      exec "$python" -I -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from redlite.cli import main; sys.exit(main())' \
        "$ROOT/python" "$@"
    fi
  done
done
echo "redlite needs Python 3.10 or later: brew install python" >&2
exit 1
EOF
chmod 0755 "$STAGE/bin/redlite"

cp "$ROOT/LICENSE" "$ROOT/NOTICE.md" "$ROOT/VERSION" "$STAGE/"
# dev57: the Python launcher (pure stdlib) travels with the binaries, for Homebrew and tarball users
# (the launcher reads the skill from ROOT/integrations, ROOT being the folder that holds the redlite package)
SKILL=integrations/claude-code/redlite-worker
mkdir -p "$STAGE/python/$(dirname "$SKILL")"
if [[ -e "$ROOT/.git" ]]; then
  # tracked files only, as they are in the working tree: an ignored one (.DS_Store, a log) must not be published
  (cd "$ROOT" && git ls-files -z -- redlite "$SKILL" | tar --null -T - -cf -) | tar -xf - -C "$STAGE/python"
else
  # a source tree without git has no list of its files. No caller needs this today: release.sh and ci.yml run in a
  # checkout, and Homebrew installs the finished tarball.
  cp -R "$ROOT/redlite" "$STAGE/python/"
  cp -R "$ROOT/$SKILL" "$STAGE/python/$(dirname "$SKILL")/"
fi
got="$("$STAGE/bin/redlite" --version)" || got=""
[[ "$got" == "redlite $VERSION" ]] ||
  { echo "the staged bin/redlite --version answered '$got', not 'redlite $VERSION'" >&2; exit 1; }
# that run leaves them (-I ignores PYTHONDONTWRITEBYTECODE), and a tree without git can carry some
find "$STAGE/python" -name __pycache__ -prune -exec rm -rf {} +
COMMIT="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
git -C "$ROOT" diff --quiet 2>/dev/null || COMMIT="$COMMIT+dirty"
{
  echo "version  $VERSION"
  echo "commit   $COMMIT"
  echo "built    $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  echo "mcpu     $MCPU"
  echo "minos    $MACOSX_DEPLOYMENT_TARGET"
  echo "machine  $(sysctl -n machdep.cpu.brand_string 2>/dev/null || uname -m)"
  echo "macos    $(sw_vers -productVersion 2>/dev/null || echo unknown)"
  echo "clang    $(xcrun --sdk "${REDLITE_SDK:-macosx}" clang --version | head -1)"
} >"$STAGE/BUILDINFO"
cat >"$STAGE/INSTALL.md" <<EOF
# Red Lite $VERSION native runtime (macOS arm64)

Binaries of the native Red Lite runtime for Qwen3-Next-80B-A3B (\`redlite-generate\`, \`redlite-server\`,
\`redlite-engine\`) and Qwen4-35B-A3B (\`redlite-qwen4\`, \`redlite-qwen4-server\`) GGUF files on Apple Silicon
(C / Objective-C / Metal, no Python and no llama.cpp at run time). Built with
\`-mcpu=$MCPU\` for macOS $MACOSX_DEPLOYMENT_TARGET or later; the Metal kernels are compiled on your GPU at start-up. See BUILDINFO for the
commit and the build machine.

## Verify and install

    shasum -a 256 -c $NAME.tar.gz.sha256
    tar -xzf $NAME.tar.gz

Binaries downloaded with a browser carry the quarantine attribute; clear it with
\`xattr -dr com.apple.quarantine $NAME\` if macOS refuses to run them.

## Model

The model is not included. The reference file is Bartowski's
\`Qwen_Qwen3-Next-80B-A3B-Instruct-IQ2_XXS.gguf\` from
https://huggingface.co/bartowski/Qwen_Qwen3-Next-80B-A3B-Instruct-GGUF (put it in \`models/\`).
With the launcher, \`redlite download\` fetches the curated files into ~/.redlite/models (\`redlite models\` lists
them); for Qwen4 on the native server: \`redlite download qwen4-ista-iq3s\` and \`redlite download qwen4-table\`.
\`redlite download\` needs the Hugging Face CLI (\`hf\`: \`brew install hf\`, or \`python3 -m pip install -U
huggingface_hub\`); \`redlite download NAME --dry-run\` prints the URLs and the folder for a download by hand.
\`redlite chat\`, \`serve --native\` and \`serve --qwen4\` refuse a model file of the catalog that is smaller than the
catalog says (a copy that was cut); MTP heads are not checked, a cut of a few MB may pass, and
\`REDLITE_SKIP_SIZE_CHECK=1\` skips the check.

## Run

    redlite-generate MODEL.gguf --prompt "Hello" --cache-mib 4096       # 24 GiB Macs: 4 GiB expert cache
    redlite-generate MODEL.gguf --prompt "Hello" --cache-mib 22528      # >= 40 GiB: every expert resident
    redlite-server MODEL.gguf --port 8080 --cache-mib 4096              # OpenAI /v1/chat/completions (SSE), Anthropic /v1/messages
    redlite-qwen4-server QWEN4.gguf --port 8080 --api-key-file FILE     # Qwen4, the same APIs (key: FILE's first line)

\`redlite-generate --help\`, \`redlite-server --help\` and \`redlite-qwen4-server --help\` list every option. The
Python launcher (\`redlite chat\`, \`redlite serve --native\`, \`redlite serve --qwen4 --native\`, \`redlite delegate\`,
\`redlite setup-claude-code\`; Python 3.10 or later) is the \`redlite\` command in \`bin/\`, with its code in
\`python/\`; it keeps its models in ~/.redlite/models (\`REDLITE_MODELS\` changes it). From the folder that holds
$NAME:

    export PATH="\$PWD/$NAME/bin:\$PATH"
    redlite doctor

To keep it, put the \`export\` line in your shell's profile (~/.zshrc) with the folder's full path in place of
\$PWD, for example \`export PATH="\$HOME/.../$NAME/bin:\$PATH"\`. A symbolic link to \`bin/redlite\` works, a
copy does not, because the script looks for the files next to it.

\`redlite serve --qwen4\` without \`--native\` runs llama.cpp, which is not included: build llama-server at the
commit \`scripts/bootstrap_qwen4.sh\` of the source repository pins and set \`REDLITE_QWEN4_LLAMA_SERVER\` to its
path, or serve with \`--native\`. A server \`redlite delegate\` starts by itself is the llama.cpp one unless it is
given \`--native\` (or \`REDLITE_DELEGATE_NATIVE=1\`): \`redlite delegate --native --build ista-iq3s --cwd DIR "TASK"\`.
\`redlite doctor\` lists what it finds.

## Update and remove

Update: unpack the new tarball and point the PATH line at it. Then, only if you use them:
\`redlite setup-claude-code\` (the Claude Code skill is a copy) and \`redlite service restart\`.

Remove, in this order, because the first two steps need the \`redlite\` command:

1. \`redlite service uninstall\`, the login service.
2. \`redlite gpu-limit --off\`, only if you ran \`redlite gpu-limit\` (it asks for your password).
3. The folder ~/.claude/skills/redlite-worker (with \`--project\`: the one under that project's .claude/).
4. The provider \`redlite-qwen4\` or \`redlite\` in pi's models.json (~/.pi/agent/models.json).
5. This folder and its PATH line.
6. The models, tens of GB: ~/.redlite/models, or the folder in \`REDLITE_MODELS\`.
7. ~/.cache/redlite and ~/Library/Logs/redlite, and any \`--state-dir\` folder you made.

When this folder is already gone, what is left of the first two steps (the GPU limit itself goes at the next
restart):

    sudo launchctl bootout system/com.redlite.gpulimit
    sudo rm /Library/LaunchDaemons/com.redlite.gpulimit.plist
    launchctl bootout gui/\$(id -u)/com.redlite.server
    rm ~/Library/LaunchAgents/com.redlite.server.plist

Homebrew does all of this: \`brew tap alfofire2/redlite https://github.com/alfofire2/red-lite\`, \`brew trust --tap alfofire2/redlite\`, \`brew install redlite\`.
On macOS 15 or later it installs from the release's bottle once that is published. Without one, and on macOS 14, Homebrew
wants Command Line Tools that support your macOS: update them from Software Update (or \`xcode-select --install\`),
or use this tarball.
EOF

COPYFILE_DISABLE=1 tar -C "$(dirname "$STAGE")" -czf "$OUTDIR/$NAME.tar.gz" "$NAME"
(cd "$OUTDIR" && shasum -a 256 "$NAME.tar.gz" >"$NAME.tar.gz.sha256" && shasum -a 256 -c "$NAME.tar.gz.sha256")
echo "Packaged $OUTDIR/$NAME.tar.gz ($(du -h "$OUTDIR/$NAME.tar.gz" | cut -f1))"
