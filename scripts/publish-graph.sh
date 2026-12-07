#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
test "$RUNNER_ENVIRONMENT" = github-hosted
test "$GITHUB_REPOSITORY" = apoistecnologia-gif/brasil-open-cartography
test "$GITHUB_REF" = refs/heads/hml/brazil-graph-20261207
test "$GH_REPO" = "$GITHUB_REPOSITORY"
case "$WORK" in "$RUNNER_TEMP"/brasil-graph.*) ;; *) exit 1;; esac
test -d "$WORK" && test ! -L "$WORK"
cd "$WORK"
sha256sum -c GRAPH-SHA256SUMS
tag="brasil-graph-261206-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
gh release create "$tag" --draft --target "$GITHUB_SHA" --title "Brazil OSM Valhalla graph candidate $GITHUB_RUN_ID" --notes-file "$GITHUB_WORKSPACE/GRAPH-RELEASE-NOTES.md"
: > GRAPH-PARTS-SHA256SUMS
bytes=$(stat -c %s valhalla_tiles.tar)
test "$bytes" -gt 100000000 && test "$bytes" -le 8000000000
offset=0;index=0
while (( offset < bytes )); do
  part=$(printf 'valhalla_tiles.tar.part-%02d' "$index")
  length=$((bytes-offset))
  if (( length > 1000000000 )); then length=1000000000; fi
  test "$(df -B1 --output=avail "$WORK" | tail -1)" -ge $((length+3221225472))
  dd if=valhalla_tiles.tar of="$part" bs=1000000 skip=$((offset/1000000)) count=$(((length+999999)/1000000)) status=none
  test "$(stat -c %s "$part")" = "$length"
  sha256sum "$part" >> GRAPH-PARTS-SHA256SUMS
  gh release upload "$tag" "$part"
  rm -- "$part"
  offset=$((offset+length));index=$((index+1))
done
cp "$GITHUB_WORKSPACE/GRAPH-RELEASE-NOTES.md" ODbL-NOTICE.md
sha256sum GRAPH-SHA256SUMS GRAPH-PARTS-SHA256SUMS routes.json graph-provenance.json ODbL-NOTICE.md > GRAPH-METADATA-SHA256SUMS
gh release upload "$tag" GRAPH-SHA256SUMS GRAPH-PARTS-SHA256SUMS routes.json graph-provenance.json ODbL-NOTICE.md GRAPH-METADATA-SHA256SUMS
# Drafts are not resolvable by tag endpoint until publication. Resolve ID from exact draft listing.
release_id=$(gh api "repos/$GITHUB_REPOSITORY/releases?per_page=100" --jq ".[] | select(.tag_name == \"$tag\" and .draft == true and .target_commitish == \"$GITHUB_SHA\") | .id")
[[ "$release_id" =~ ^[0-9]+$ ]]
gh api "repos/$GITHUB_REPOSITORY/releases/$release_id" > release.json
python3 -B - <<'PY'
import hashlib,json,pathlib
r=json.loads(pathlib.Path('release.json').read_text())
assert r['draft'] is True
checks={}
for file in ['GRAPH-PARTS-SHA256SUMS','GRAPH-METADATA-SHA256SUMS']:
    for line in pathlib.Path(file).read_text().splitlines():
        h,n=line.split('  ');assert n not in checks;checks[n]=h
checks['GRAPH-METADATA-SHA256SUMS']=hashlib.sha256(pathlib.Path('GRAPH-METADATA-SHA256SUMS').read_bytes()).hexdigest()
assets={a['name']:a for a in r['assets']}
assert set(assets)==set(checks)
for n,h in checks.items():
    a=assets[n]
    assert a['state']=='uploaded' and a['digest']=='sha256:'+h and 0<a['size']<2*1024**3
assert sum(a['size'] for n,a in assets.items() if n.startswith('valhalla_tiles.tar.part-'))==pathlib.Path('valhalla_tiles.tar').stat().st_size
print("GRAPH_RELEASE_ASSET_DIGESTS_VERIFIED",len(assets))
PY
# Keep a failed-QA graph in its draft for recovery only. Never publish or activate it.
if ! python3 -B -c 'import json; p=json.load(open("graph-provenance.json")); raise SystemExit(0 if p["qa_passed"] is True and p["route_passed"]==41 else 2)'; then
  echo "GRAPH_DRAFT_RETAINED_QA_FAILED RELEASE_ID=$release_id"
  cat GRAPH-SHA256SUMS
  exit 2
fi
gh api "repos/$GITHUB_REPOSITORY/releases/$release_id" --method PATCH -F draft=false -F prerelease=true -f make_latest=false > published.json
python3 -B -c 'import json; r=json.load(open("published.json")); assert r["draft"] is False and r["prerelease"] is True'

gh api "repos/$GITHUB_REPOSITORY/releases/tags/$tag" --jq '{id,tag_name,draft,prerelease,html_url,assets:[.assets[]|{name,size,digest}]}'
cat GRAPH-SHA256SUMS
echo PUBLIC_OPEN_GRAPH_PERSISTED_NOT_INSTALLED
