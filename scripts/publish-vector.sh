#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
test "$RUNNER_ENVIRONMENT" = github-hosted
test "$GITHUB_REPOSITORY" = apoistecnologia-gif/brasil-open-cartography
test "$GITHUB_REF" = refs/heads/hml/brazil-vector-20261207
test -n "$WORK" && test -d "$WORK" && test ! -L "$WORK"
case "$WORK" in "$RUNNER_TEMP"/brasil-vector.*) ;; *) exit 1;; esac
cd "$WORK"
sha256sum -c MAP-SHA256SUMS
python3 -B "$GITHUB_WORKSPACE/scripts/verify-national-vector.py" --archive brasil.pmtiles > report-recheck.json
cmp coverage-report.json report-recheck.json
tag="brasil-vector-poi-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
# Draft until all open-data assets and their recorded digests have been verified.
release_id=$(gh api --method POST "repos/$GITHUB_REPOSITORY/releases" -f tag_name="$tag" -f target_commitish="$GITHUB_SHA" -f name="Brazil OSM vector POI candidate $GITHUB_RUN_ID" -F draft=true -F prerelease=true -f body="$(cat "$GITHUB_WORKSPACE/RELEASE-NOTES.md")" --jq .id)
[[ "$release_id" =~ ^[0-9]+$ ]]
echo "BHO734_DRAFT_RELEASE_ID=$release_id"
upload() {
  local name="$1"
  [[ "$name" =~ ^[A-Za-z0-9._-]+$ ]]
  curl --fail --silent --show-error --proto '=https' --connect-timeout 20 --max-time 900 -X POST -H "Authorization: Bearer $GH_TOKEN" -H 'Content-Type: application/octet-stream' --data-binary "@$name" "https://uploads.github.com/repos/$GITHUB_REPOSITORY/releases/$release_id/assets?name=$name" -o asset-response.json
  python3 -B - "$name" <<'PY'
import hashlib,json,pathlib,sys
p=pathlib.Path(sys.argv[1]);a=json.loads(pathlib.Path('asset-response.json').read_text())
with p.open('rb') as f:d=hashlib.file_digest(f,'sha256').hexdigest()
assert a['name']==p.name and a['state']=='uploaded' and a['size']==p.stat().st_size and a['digest']=='sha256:'+d
PY
}
: > PARTS-SHA256SUMS
bytes=$(stat -c %s brasil.pmtiles)
test "$bytes" -gt 1500000000 && test "$bytes" -le 3200000000
chunk=1000000000
offset=0
index=0
while (( offset < bytes )); do
  part=$(printf 'brasil.pmtiles.part-%02d' "$index")
  remaining=$((bytes-offset))
  length=$chunk
  if (( remaining < length )); then length=$remaining; fi
  test "$(df -B1 --output=avail "$WORK" | tail -1)" -ge $((length+3221225472))
  # Only one extra part exists on disk at any time.
  dd if=brasil.pmtiles of="$part" bs=1000000 skip=$((offset/1000000)) count=$(((length+999999)/1000000)) status=none
  test "$(stat -c %s "$part")" = "$length"
  sha256sum "$part" >> PARTS-SHA256SUMS
  upload "$part"
  rm -- "$part"
  offset=$((offset+length)); index=$((index+1))
done
cp "$GITHUB_WORKSPACE/RELEASE-NOTES.md" ODbL-NOTICE.md
sha256sum MAP-SHA256SUMS PARTS-SHA256SUMS coverage-report.json provenance.json trial.yml ODbL-NOTICE.md > METADATA-SHA256SUMS
for name in MAP-SHA256SUMS PARTS-SHA256SUMS coverage-report.json provenance.json trial.yml ODbL-NOTICE.md METADATA-SHA256SUMS; do upload "$name"; done
# Independently compare service-recorded asset checksums, lengths and upload state.
gh api "repos/$GITHUB_REPOSITORY/releases/$release_id" > release.json
python3 -B - <<'PY'
import json,pathlib,hashlib
r=json.loads(pathlib.Path('release.json').read_text())
assert r['draft'] is True
checks={}
for file in ['PARTS-SHA256SUMS','METADATA-SHA256SUMS']:
    for line in pathlib.Path(file).read_text().splitlines():
        h,n=line.split('  ');assert n not in checks;checks[n]=h
checks['METADATA-SHA256SUMS']=hashlib.sha256(pathlib.Path('METADATA-SHA256SUMS').read_bytes()).hexdigest()
assets={a['name']:a for a in r['assets']}
assert set(assets)==set(checks)
for n,h in checks.items():
    a=assets[n]
    assert a['state']=='uploaded' and a['digest']=='sha256:'+h and 0<a['size']<2*1024**3,(n,'asset integrity')
total=sum(a['size'] for n,a in assets.items() if n.startswith('brasil.pmtiles.part-'))
assert total==pathlib.Path('brasil.pmtiles').stat().st_size
print('RELEASE_ASSET_DIGESTS_VERIFIED',len(assets),total)
PY
echo "BHO734_VERIFIED_DRAFT_RELEASE_ID=$release_id"
cat MAP-SHA256SUMS
echo VECTOR_DRAFT_PERSISTED_NOT_PUBLISHED_NOT_INSTALLED
