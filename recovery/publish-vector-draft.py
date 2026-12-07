import pathlib as P,subprocess,json,hashlib,re,os
repo="apoistecnologia-gif/brasil-open-cartography"
assert os.environ["GITHUB_REPOSITORY"]==repo and os.environ["RUNNER_ENVIRONMENT"]=="github-hosted"
assert os.environ["GITHUB_REF"]=="refs/heads/hml/recover-vector-release-20261207"
x=json.loads(P.Path("recovery/vector-pins.json").read_text())
assert x["release_id"]==472705487 and x["run_id"]=="47876413754" and x["archive_sha256"]=="aabdc55e42684e933965c90e6d78d95f7490c424aee168a658ed09b1f7e46348"
def api(endpoint,*args):
    return subprocess.check_output(["gh","api","repos/"+repo+"/"+endpoint,*args],timeout=90)
endpoint="releases/"+str(x["release_id"])
r=json.loads(api(endpoint))
def validate(r,draft):
    assert r["id"]==x["release_id"] and r["tag_name"]==x["tag"] and r["target_commitish"]==x["commit"] and r["draft"] is draft
    assert len(r["assets"])==len(x["assets"])
    assets={a["name"]:a for a in r["assets"]}
    assert set(assets)==set(x["assets"])
    for n,a in assets.items():
        v=x["assets"][n]
        assert a["size"]==v["size"] and a["digest"]=="sha256:"+v["sha256"] and a["state"]=="uploaded"
    return assets
assets=validate(r,True)
parts={n for n in assets if re.fullmatch(r"brasil\.pmtiles\.part-\d\d",n)}
assert len(parts)==3 and sum(assets[n]["size"] for n in parts)==x["archive_bytes"]
meta=set(assets)-parts
assert meta=={"MAP-SHA256SUMS","PARTS-SHA256SUMS","METADATA-SHA256SUMS","coverage-report.json","provenance.json","trial.yml","ODbL-NOTICE.md"}
raw={}
for n in sorted(meta):
    assert assets[n]["size"]<=2*1024**2
    data=api("releases/assets/"+str(assets[n]["id"]),"-H","Accept: application/octet-stream")
    assert len(data)==x["assets"][n]["size"] and hashlib.sha256(data).hexdigest()==x["assets"][n]["sha256"],n
    raw[n]=data
def manifest(n,expected):
    rows={}
    for l in raw[n].decode("ascii").splitlines():
        m=re.fullmatch(r"([a-f0-9]{64})  ([A-Za-z0-9._-]+)",l)
        assert m and m[2] in expected and m[2] not in rows
        rows[m[2]]=m[1]
    assert set(rows)==expected
    return rows
for n,h in {**manifest("METADATA-SHA256SUMS",meta-{"METADATA-SHA256SUMS"}),**manifest("PARTS-SHA256SUMS",parts)}.items():assert x["assets"][n]["sha256"]==h
assert manifest("MAP-SHA256SUMS",{"brasil.pmtiles"})["brasil.pmtiles"]==x["archive_sha256"]
p=json.loads(raw["provenance.json"])
assert p["archive_bytes"]==x["archive_bytes"] and p["archive_sha256"]==x["archive_sha256"] and p["source_commit"]==x["commit"] and p["run_id"]==x["run_id"] and p["run_attempt"]==x["run_attempt"] and p["activation"] is False
assert p["source_sha256"]=="3d3c361837fa97c0eee66c1714e422176063b022e1a0fea6b1e96459e55dfe95"
assert p["schema_sha256"]==x["assets"]["trial.yml"]["sha256"] and p["coverage_sha256"]==x["assets"]["coverage-report.json"]["sha256"]
q=json.loads(raw["coverage-report.json"])
assert q["archive_bytes"]==x["archive_bytes"] and q["activation"] is False and not q["failures"] and q["osm_attribution_verified"] is True and len(q["city_samples"])==41 and all(v["road_counts"]["15"]>0 for v in q["city_samples"].values())
# GitHub creates the tag when publishing the draft. Update by ID, not by draft tag lookup.
print("VECTOR_DRAFT_METADATA_VERIFIED",json.dumps({"id":r["id"],"assets":len(assets),"bytes":x["archive_bytes"],"sha256":x["archive_sha256"]}),flush=True)
published=json.loads(api(endpoint,"--method","PATCH","-F","draft=false","-F","prerelease=true","-f","make_latest=false"))
validate(published,False);assert published["prerelease"] is True
tag=json.loads(api("git/ref/tags/"+x["tag"]))
assert tag["ref"]=="refs/tags/"+x["tag"] and tag["object"]["type"]=="commit" and tag["object"]["sha"]==x["commit"]
print("VECTOR_RELEASE_RECOVERED_NOT_INSTALLED",json.dumps({"id":published["id"],"tag":x["tag"],"commit":x["commit"],"assets":len(assets)}),flush=True)
