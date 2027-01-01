#!/bin/sh
set -eu

INSTALL_DIR="${DV_ANALYZE_INSTALL_DIR:-$HOME/.local/bin}"
DOWNLOAD_URL="${DV_ANALYZE_URL:-https://dv-analyzer.xbmc4lyfe.com/dv_analyze}"

LOCAL_MODE=0
if [ "${1:-}" = "--local" ]; then
  LOCAL_MODE=1
fi

for dep in python3 docker; do
  if ! command -v "$dep" >/dev/null 2>&1; then
    printf 'Warning: %s not found in PATH (required to run dv_analyze).\n' "$dep" >&2
  fi
done

mkdir -p "$INSTALL_DIR"
TMP_BIN="${INSTALL_DIR}/.dv_analyze.tmp.$$"
trap 'rm -f "$TMP_BIN"' EXIT

if [ "$LOCAL_MODE" -eq 1 ]; then
  SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
  SRC_BIN="${SCRIPT_DIR}/bin/dv_analyze"
  if [ ! -f "$SRC_BIN" ]; then
    printf 'Error: %s not found.\n' "$SRC_BIN" >&2
    exit 1
  fi
  cp "$SRC_BIN" "$TMP_BIN"
else
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$DOWNLOAD_URL" -o "$TMP_BIN"
  elif command -v wget >/dev/null 2>&1; then
    wget -qO "$TMP_BIN" "$DOWNLOAD_URL"
  else
    printf 'Error: curl or wget is required to download dv_analyze.\n' >&2
    exit 1
  fi
fi

chmod 0755 "$TMP_BIN"
mv -f "$TMP_BIN" "${INSTALL_DIR}/dv_analyze"
ln -sf dv_analyze "${INSTALL_DIR}/dv-analyze"

printf 'Installed dv_analyze and dv-analyze -> %s\n' "${INSTALL_DIR}/dv_analyze"

case ":$PATH:" in
  *":${INSTALL_DIR}:"*) ;;
  *)
    printf '\nNote: %s is not on your PATH.\n' "$INSTALL_DIR"
    printf 'Add this to your shell profile (~/.bashrc, ~/.zshrc, etc.):\n'
    printf '  export PATH="%s:$PATH"\n' "$INSTALL_DIR"
    ;;
esac

printf '\nExamples:\n'
printf '  dv_analyze media_folder/\n'
printf '  dv_analyze movie.mkv --verify-residuals | jq .\n'
printf '  dv_analyze disc.iso --probe-mb 1024 -o ./out\n'
