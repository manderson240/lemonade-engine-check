#!/usr/bin/env bash
# Play the demo shots 0 to 5 in order for a one-take screen recording. Every shot replays
# committed evidence, so no server or model is needed and nothing is loaded.
# Usage: scripts/demo.sh             press Enter before each shot
#        scripts/demo.sh --sleep N   wait N seconds before each shot
#        scripts/demo.sh --no-pause  no pause (for a dry run or a test)
set -eu
cd "$(dirname "$0")/.."
MODE=enter
WAIT=0
case "${1:-}" in
  "") ;;
  --sleep) MODE=sleep; WAIT="${2:?--sleep needs a number of seconds}" ;;
  --no-pause) MODE=none ;;
  *) echo "usage: $0 [--sleep N | --no-pause]" >&2; exit 2 ;;
esac

pause() {
  case "$MODE" in
    enter) read -r -p "(Enter) " _ ;;
    sleep) sleep "$WAIT" ;;
    none) ;;
  esac
}
shot() { pause; printf '\n\033[1m# %s\033[0m\n' "$1"; }
run() { printf '\033[2m$ %s\033[0m\n' "$*"; "$@"; }

echo "Every shot below is replayed from committed evidence. No server or model is used."
echo "Caption each one \"Replayed from committed evidence\"."
echo "Only for live footage cut in later: check the HRX engine_build first. Run these yourself:"
echo "  curl -s http://localhost:13305/api/v1/health"
echo "  cat /var/cache/lemonade/bin/llamacpp-hrx/hrx/version.txt"
echo "hrx-b129 reproduces the json_object FAIL live. hrx-b148 or later does not."

shot "0. The failure: Codex saw a disconnect, the server knew why."
run scripts/cold_open.sh

shot "1. The recommendation from one quick start run."
run sed -n '1,25p' results/published/try-it-latest/report.md
if [ "$MODE" != none ]; then
  python3 -m webbrowser -t "file://$PWD/results/published/try-it-latest/report.html" >/dev/null || true
fi

shot "2. A Codex run that works: Qwen3-4B at 32768."
run scripts/cold_open.sh --success

shot "3. bisect names the layer: the HRX engine build."
run cat results/published/bisect/console.txt

shot "4. The HumanEval payoff: local and cloud through Lemonade."
for f in results/humaneval-eval/{B-strong,C-cloud}-r{1,2}/grade.json; do
  python3 -c "import json,sys; g=json.load(open(sys.argv[1])); print(sys.argv[1], 'final plus', g['final']['plus'], 'of', g['final']['tasks'])" "$f"
done
run grep -h '"router"\|"max_cloud_calls"' results/humaneval-eval/B-strong-r1/meta.json results/humaneval-eval/B-strong-r2/meta.json

shot "5. The tool an agent calls: the official MCP Python SDK against enginecheck mcp."
run cat results/published/mcp-sdk-client.txt
