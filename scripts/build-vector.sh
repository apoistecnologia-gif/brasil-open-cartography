#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
test "$RUNNER_ENVIRONMENT" = github-hosted
test "$GITHUB_REPOSITORY" = apoistecnologia-gif/brasil-open-cartography
test "$GITHUB_REF" = refs/heads/hml/brazil-vector-20261207
test "$(id -u)" != 0
test "$(df -B1 --output=avail "$RUNNER_TEMP" | tail -1)" -ge 13958643712
test "$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)" -ge 6291456
work=$(mktemp -d "$RUNNER_TEMP/brasil-vector.XXXXXXXX")
printf 'work=%s\n' "$work" >> "$GITHUB_OUTPUT"
cd "$work"
url=https://download.geofabrik.de/south-america/brazil-latest.osm.pbf
pbf="$work/nordeste.osm.pbf"
max_bytes=2600000000
curl -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 20 --max-time 45 --retry 5 --retry-connrefused --retry-delay 5 --retry-max-time 180 --max-filesize 4096 "$url.md5" -o check.txt
check=$(awk 'NR==1{print $1}' check.txt)
[[ "$check" =~ ^[a-f0-9]{32}$ ]]
deadline=$(( $(date +%s) + 4800 ))
for attempt in 1 2 3 4 5 6 7 8; do
  before=0
  if test -f "$pbf"; then before=$(stat -c %s "$pbf"); fi
  remaining=$((deadline - $(date +%s)))
  test "$remaining" -gt 0
  if (( remaining > 1000 )); then remaining=1000; fi
  test "$(df -B1 --output=avail "$work" | tail -1)" -ge $((max_bytes - before + 10737418240))
  rc=0
  curl -fsSL --proto '=https' --proto-redir '=https' --max-redirs 3 --connect-timeout 20 --continue-at - --max-time "$remaining" --speed-limit 32768 --speed-time 90 --max-filesize "$max_bytes" "$url" -o "$pbf" || rc=$?
  actual=$(stat -c %s "$pbf" 2>/dev/null || echo 0)
  echo "BHO734_SOURCE_BYTES=$actual CURL_EXIT=$rc"
  test "$actual" -ge "$before" && test "$actual" -le "$max_bytes"
  if test "$rc" = 0 || test "$rc" = 33; then
    if echo "$check  $pbf" | md5sum -c --status; then break; fi
    test "$rc" != 0 || exit 1
  fi
  case "$rc" in 6|7|18|28|55|56) sleep 5 ;; *) exit "$rc";; esac
done
echo "$check  $pbf" | md5sum -c -
test "$(stat -c %s "$pbf")" -ge 1500000000
sha256sum "$pbf" > SOURCE-SHA256SUMS
cat SOURCE-SHA256SUMS
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-redirs 4 --connect-timeout 20 --max-time 240 --max-filesize 209715200 https://github.com/onthegomap/planetiler/releases/download/v0.10.2/planetiler.jar -o planetiler.jar
printf '%s  %s\n' f310bd0413e2e4512b27f4046d418664e8e1d3bf31603c2a70e23de06c167e4d planetiler.jar | sha256sum -c -
if test -n "${JAVA_HOME_25_X64:-}" && test -x "$JAVA_HOME_25_X64/bin/java"; then export JAVA_HOME="$JAVA_HOME_25_X64"; export PATH="$JAVA_HOME/bin:$PATH"; fi
java -version 2>java-version.txt
cat java-version.txt
grep -Eq 'version "25\.' java-version.txt
cp "$GITHUB_WORKSPACE/schema/nordeste.yml" trial.yml
python3 -B - <<'PY'
import os,pathlib,shutil,signal,subprocess,time,json
G=1024**3
def mem():
    return int(next(l.split()[1] for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if l.startswith('MemAvailable:')))*1024
assert shutil.disk_usage('.').free>=10*G and mem()>=5*G
cmd=['java','-Xmx3g','-jar','planetiler.jar',str(pathlib.Path('trial.yml').resolve()),'--output='+str(pathlib.Path('brasil.pmtiles').resolve()),'--bounds=-74.0,-34.0,-28.0,6.0','--minzoom=6','--maxzoom=15','--threads=2','--storage=mmap','--nodemap-storage=mmap','--compress-temp=true']
start=time.monotonic()
p=subprocess.Popen(cmd,start_new_session=True)
disk=shutil.disk_usage('.').free; memory=mem()
try:
    while p.poll() is None:
        disk=min(disk,shutil.disk_usage('.').free); memory=min(memory,mem())
        if disk<3*G or memory<512*1024**2 or time.monotonic()-start>=1800:
            raise RuntimeError('resource_or_deadline_gate')
        time.sleep(1)
    if p.returncode!=0: raise RuntimeError('planetiler_failed')
finally:
    if p.poll() is None:
        os.killpg(p.pid,signal.SIGTERM)
        try:p.wait(timeout=10)
        except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
    print('VECTOR_BUILD_RESOURCES',json.dumps({'seconds':round(time.monotonic()-start,2),'minimum_disk_free_bytes':disk,'minimum_available_memory_bytes':memory,'returncode':p.returncode}),flush=True)
PY
python3 -B "$GITHUB_WORKSPACE/scripts/verify-national-vector.py" --archive brasil.pmtiles > coverage-report.json
cat coverage-report.json
test "$(stat -c %s brasil.pmtiles)" -le 3200000000
sha256sum brasil.pmtiles > MAP-SHA256SUMS
cat MAP-SHA256SUMS
python3 -B - <<'PY'
import hashlib,json,pathlib,os
p=pathlib.Path('brasil.pmtiles')
def h(path):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
d={'schema':1,'source_url':'https://download.geofabrik.de/south-america/brazil-latest.osm.pbf','source_bytes':pathlib.Path('nordeste.osm.pbf').stat().st_size,'source_sha256':h('nordeste.osm.pbf'),'source_md5':pathlib.Path('check.txt').read_text().split()[0],'planetiler_version':'0.10.2','planetiler_sha256':'f310bd0413e2e4512b27f4046d418664e8e1d3bf31603c2a70e23de06c167e4d','archive_bytes':p.stat().st_size,'archive_sha256':h(p),'schema_sha256':h('trial.yml'),'coverage_sha256':h('coverage-report.json'),'java':pathlib.Path('java-version.txt').read_text().strip(),'source_commit':os.environ['GITHUB_SHA'],'run_id':os.environ['GITHUB_RUN_ID'],'run_attempt':os.environ['GITHUB_RUN_ATTEMPT'],'license':'ODbL-1.0','activation':False}
pathlib.Path('provenance.json').write_text(json.dumps(d,sort_keys=True,indent=2)+'\n')
PY
echo NATIONAL_VECTOR_VERIFIED_NOT_INSTALLED
