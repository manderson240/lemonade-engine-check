#!/usr/bin/env bash
# Waits for the pre-registered eval to finish on 50.3, then upgrades the official server to 50.5.
# Run from a host terminal (sudo is passwordless there). Output: results/upgrade-50.5.log
set -u
cd "$(dirname "$0")/.."
DEB=build/lemonade-50.5/lemonade-server_2026.50.5-debian13_amd64.deb
SHA=02513f3b7cf907621c9362e8ea0ff0723df1c024bb76e90e1d949be931922f37
LOG=results/upgrade-50.5.log
exec > >(tee -a "$LOG") 2>&1

until grep -q "^EVAL-DONE" results/eval.log; do sleep 60; done
echo "== eval done, upgrading $(date -Is)"
echo "$SHA  $DEB" | sha256sum -c - || { echo "UPGRADE-FAILED sha256"; exit 1; }
true
# Gufo (the engine 50.5 updated) runs in a container; Lemonade needs its account in the docker group.
# User approved 2026-12-04. The install below restarts lemond, which picks up the new group.
sudo usermod -aG docker lemonade && echo "lemonade added to docker group" || echo "usermod failed"
sudo apt-get install -y "./$DEB" || { echo "UPGRADE-FAILED apt"; exit 1; }
sudo systemctl restart lemond || true
for _ in $(seq 60); do
  v=$(curl -s --max-time 2 localhost:13315/api/v1/health | python3 -c "import sys,json;print(json.load(sys.stdin).get('version',''))" 2>/dev/null)
  [ -n "$v" ] && break; sleep 5
done
echo "server version now: ${v:-UNREACHABLE}"
# The engines the matrix checks, at the builds this release pins (otherwise 50.5 rows run 50.3 builds).
for spec in llamacpp:vulkan llamacpp:rocm llamacpp:cpu flm:npu loom:hrx gufo:rocm; do
  lemonade --port 13315 backends install "$spec" || echo "backend install failed: $spec"
done
lemonade --port 13315 backends | grep -E "^(llamacpp|flm|loom) |^ +(rocm|vulkan|cpu) "
true
[ "${v:-}" = "2026.50.5" ] && echo "UPGRADE-DONE $(date -Is)" || echo "UPGRADE-FAILED version ${v:-unreachable}"
