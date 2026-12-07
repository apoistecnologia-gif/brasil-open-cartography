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
tag="brasil-vector-261206-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
# Draft until all open-data assets and their recorded digests have been verified.
gh release create "$tag" --draft --target "$GITHUB_SHA" --title "Brazil OSM vector candidate $GITHUB_RUN_ID" --notes-file "$GITHUB_WORKSPACE/RELEASE-NOTES.md"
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
  gh release upload "$tag" "$part"
  rm -- "$part"
  offset=$((offset+length)); index=$((index+1))
done
cp "$GITHUB_WORKSPACE/RELEASE-NOTES.md" ODbL-NOTICE.md
sha256sum MAP-SHA256SUMS PARTS-SHA256SUMS coverage-report.json provenance.json trial.yml ODbL-NOTICE.md > METADATA-SHA256SUMS
gh release upload "$tag" MAP-SHA256SUMS PARTS-SHA256SUMS coverage-report.json provenance.json trial.yml ODbL-NOTICE.md METADATA-SHA256SUMS
# Independently compare service-recorded asset checksums, lengths and upload state.
gh api "repos/$GITHUB_REPOSITORY/releases/tags/$tag" > release.json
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
# Publish only OSM-derived open data, no app source, APK, keys or private data.
gh release edit "$tag" --draft=false --prerelease --latest=false
gh api "repos/$GITHUB_REPOSITORY/releases/tags/$tag" --jq '{id,tag_name,draft,prerelease,html_url,assets:[.assets[]|{name,size,digest}]}'
echo "VECTOR_RELEASE_TAG=$tag"
cat MAP-SHA256SUMS
echo PUBLIC_OPEN_VECTOR_PERSISTED_NOT_INSTALLED
