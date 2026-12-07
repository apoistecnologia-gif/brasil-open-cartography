#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
test "$RUNNER_ENVIRONMENT" = github-hosted
test "$GITHUB_REPOSITORY" = apoistecnologia-gif/brasil-open-cartography
test "$GITHUB_REF" = refs/heads/hml/brazil-graph-20261207
test "$(id -u)" != 0
test "$(df -B1 --output=avail "$RUNNER_TEMP" | tail -1)" -ge 13958643712
test "$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)" -ge 10485760
work=$(mktemp -d "$RUNNER_TEMP/brasil-graph.XXXXXXXX")
name="brasil-graph-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
image=ghcr.io/valhalla/valhalla-scripted@sha256:71e4d1cbc96126e59d9a603da6290ccfc14e289deb2b4bd6eaca82a7655615e8
cleanup() {
  rc=$?
  trap - EXIT
  docker inspect --format 'GRAPH_CONTAINER_STATE={{json .State}}' "$name" 2>/dev/null || true
  if docker inspect "$name" >/dev/null 2>&1; then
    docker logs --tail 80 "$name" 2>&1 || true
    docker rm -f "$name" >/dev/null 2>&1 || true
  fi
  df -h "$work" || true
  echo "GRAPH_BUILD_EXIT=$rc ACTIVATION=false"
  exit "$rc"
}
trap cleanup EXIT
printf 'work=%s\n' "$work" >> "$GITHUB_OUTPUT"
mkdir "$work/custom"
cd "$work"
url=https://download.geofabrik.de/south-america/brazil/brazil-261206.osm.pbf
pbf="$work/custom/brazil.osm.pbf"
expected=2111416979
deadline=$(( $(date +%s) + 4800 ))
for attempt in 1 2 3 4 5 6 7 8; do
  bytes=0
  if test -f "$pbf"; then bytes=$(stat -c %s "$pbf"); fi
  test "$bytes" -le "$expected"
  if test "$bytes" = "$expected"; then break; fi
  remaining=$((deadline - $(date +%s)))
  test "$remaining" -gt 0
  if (( remaining > 1000 )); then remaining=1000; fi
  test "$(df -B1 --output=avail "$work" | tail -1)" -ge $((expected - bytes + 10737418240))
  rc=0
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-redirs 3 --connect-timeout 20 --continue-at - --max-time "$remaining" --speed-limit 32768 --speed-time 90 --max-filesize "$expected" "$url" -o "$pbf" || rc=$?
  actual=$(stat -c %s "$pbf" 2>/dev/null || echo 0)
  echo "SOURCE_BYTES=$actual CURL_EXIT=$rc"
  test "$actual" -ge "$bytes" && test "$actual" -le "$expected"
  if test "$rc" = 0 && test "$actual" = "$expected"; then break; fi
  case "$rc" in 0|18|28|55|56) ;; *) exit "$rc";; esac
  sleep 3
done
test "$(stat -c %s "$pbf")" = "$expected"
printf '%s  %s\n' 3d3c361837fa97c0eee66c1714e422176063b022e1a0fea6b1e96459e55dfe95 "$pbf" | sha256sum -c -
timeout 300 docker pull "$image"
test "$(df -B1 --output=avail "$work" | tail -1)" -ge 8589934592
test "$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)" -ge 10485760
chmod 0777 "$work/custom"
chmod 0644 "$pbf"
docker run -d --name "$name" --memory=8g --memory-swap=8g --cpus=2 \
  -p 127.0.0.1:19458:8002 -v "$work/custom:/custom_files" \
  --log-opt max-size=10m --log-opt max-file=2 \
  -e server_threads=2 -e build_admins=False -e build_time_zones=False \
  -e build_elevation=False -e build_transit=False -e use_default_speeds_config=False \
  -e build_tar=True -e force_rebuild=True "$image"
start=$(date +%s)
reserve() {
  test "$(df -B1 --output=avail "$work" | tail -1)" -ge 3221225472 || { echo GRAPH_DISK_RESERVE; return 1; }
  test "$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)" -ge 1048576 || { echo GRAPH_MEMORY_RESERVE; return 1; }
  test "$(docker inspect -f '{{.State.Running}} {{.State.OOMKilled}}' "$name")" = 'true false'
}
ready=0
for ((i=0;i<900;i++)); do
  reserve
  if curl --fail --silent --max-time 2 http://127.0.0.1:19458/status > "$work/status.json"; then ready=1; break; fi
  if (( i%12==0 )); then
    echo "GRAPH_BUILD_POLL=$i"
    docker stats --no-stream --format '{{json .}}' "$name"
    df -B1 --output=avail "$work" | tail -1
  fi
  if (( $(date +%s)-start >= 4200 )); then echo GRAPH_BUILD_DEADLINE; exit 1; fi
  sleep 5
done
test "$ready" = 1
reserve
echo "GRAPH_BUILD_SECONDS=$(($(date +%s)-start))"
timeout 900 python3 -B "$GITHUB_WORKSPACE/scripts/verify-national-graph.py" --matrix "$GITHUB_WORKSPACE/scripts/municipal-samples.json" --output "$work/routes.json" &
qa=$!
while kill -0 "$qa" 2>/dev/null; do
  if ! reserve; then kill "$qa" 2>/dev/null || true; wait "$qa" || true; exit 1; fi
  sleep 2
done
qa_rc=0
wait "$qa" || qa_rc=$?
test "$qa_rc" = 0 || test "$qa_rc" = 2
export GRAPH_QA_RC="$qa_rc"
reserve
# Retain ONLY the indexed routing tile tar; never publish the container's
# config, raw PBF, logs, temp databases, or unrelated files.
mapfile -d '' -t candidates < <(find "$work/custom" -type f -name valhalla_tiles.tar -print0)
test "${#candidates[@]}" = 1
archive="${candidates[0]}"
test ! -L "$archive"
size=$(stat -c %s "$archive")
test "$size" -gt 100000000 && test "$size" -le 8000000000
# Check that the running configuration selected this exact tile extract.
python3 -B - "$work/custom" "$archive" <<'PY'
import json,pathlib,sys
root=pathlib.Path(sys.argv[1])
a=pathlib.Path(sys.argv[2])
configs=list(root.rglob("valhalla.json"))
assert len(configs)==1 and not configs[0].is_symlink()
c=json.loads(configs[0].read_text())
expected="/custom_files/"+a.relative_to(root).as_posix()
assert c["mjolnir"]["tile_extract"]==expected, "runtime tile_extract mismatch"
print("GRAPH_RUNTIME_TILE_EXTRACT_CONFIRMED")
PY
docker stop -t 30 "$name" >/dev/null
mv "$archive" "$work/valhalla_tiles.tar"
test "$(stat -c %s "$work/valhalla_tiles.tar")" = "$size"
sha256sum valhalla_tiles.tar > GRAPH-SHA256SUMS
cat GRAPH-SHA256SUMS
python3 -B - <<'PY'
import hashlib,json,os,pathlib
def h(p):
    with open(p,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
p=pathlib.Path('valhalla_tiles.tar')
r=json.loads(pathlib.Path('routes.json').read_text())
assert len(r)==41 and all(type(v.get('ok')) is bool for v in r)
passed=all(v['ok'] for v in r)
assert passed==(os.environ['GRAPH_QA_RC']=='0')
d={'schema':1,'source_url':'https://download.geofabrik.de/south-america/brazil/brazil-261206.osm.pbf','source_bytes':2111416979,'source_sha256':'3d3c361837fa97c0eee66c1714e422176063b022e1a0fea6b1e96459e55dfe95','image':'ghcr.io/valhalla/valhalla-scripted@sha256:71e4d1cbc96126e59d9a603da6290ccfc14e289deb2b4bd6eaca82a7655615e8','archive_bytes':p.stat().st_size,'archive_sha256':h(p),'route_report_sha256':h('routes.json'),'route_samples':41,'qa_passed':passed,'route_passed':sum(v['ok'] for v in r),'source_commit':os.environ['GITHUB_SHA'],'run_id':os.environ['GITHUB_RUN_ID'],'run_attempt':os.environ['GITHUB_RUN_ATTEMPT'],'license':'ODbL-1.0','activation':False}
pathlib.Path('graph-provenance.json').write_text(json.dumps(d,sort_keys=True,indent=2)+'\n')
PY
echo "GRAPH_RETAINABLE_CANDIDATE_QA_EXIT=$qa_rc NOT_INSTALLED"
