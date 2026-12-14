#!/usr/bin/env python3
"""Read-only national vector candidate QA; not a live install or coverage promise."""
import argparse,importlib.util,json,pathlib,struct,subprocess
P=pathlib.Path
base=P(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("pmtiles_probe",base/"pmtiles_local.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
matrix=base/"municipal-samples.json"
EXPECTED_SCHEMA={
    "buildings":({},14), "green":({},12), "poi":({"name":"String"},14),
    "places":({"class":"String","name":"String"},9),
    "roads":({"bridge":"String","class":"String","name":"String","tunnel":"String"},6),
    "water":({},6), "waterway":({},9),
}
def verify_schema(meta):
    layers=meta.get("vector_layers")
    assert isinstance(layers,list) and len(layers)==len(EXPECTED_SCHEMA),"layer count"
    observed={x["id"]:(x.get("fields",{}),x.get("minzoom")) for x in layers}
    assert observed==EXPECTED_SCHEMA,("layer schema drift",observed)
    assert all(x.get("maxzoom")==15 for x in layers),"layer maxzoom"
    assert isinstance(meta.get("attribution"),str) and "OpenStreetMap" in meta["attribution"],"OSM attribution missing"
    return sorted(observed)
def schema_self_test():
    import copy
    meta={"attribution":"© OpenStreetMap contributors","vector_layers":[{"id":k,"fields":v[0],"minzoom":v[1],"maxzoom":15} for k,v in EXPECTED_SCHEMA.items()]}
    assert verify_schema(meta)==sorted(EXPECTED_SCHEMA)
    for mutate in (lambda x:x.pop("attribution"),lambda x:x["vector_layers"].pop(),lambda x:x["vector_layers"][0].update(maxzoom=14),lambda x:x["vector_layers"][0]["fields"].update(unexpected="String"),lambda x:x["vector_layers"].append(x["vector_layers"][0])):
        bad=copy.deepcopy(meta);mutate(bad)
        try:verify_schema(bad)
        except AssertionError:pass
        else:raise AssertionError("invalid national schema accepted")
    print("NATIONAL_VECTOR_SCHEMA_ATTRIBUTION_QA_OK")
def samples():
    rows=json.loads(matrix.read_text(encoding="utf-8"))
    assert len(rows)==41 and sum(k=="capital" for k,_ in rows)==27 and sum(k=="interior" for k,_ in rows)==14
    return rows
def verify(path):
    path=P(path).resolve(strict=True);assert path.is_file()
    size=path.stat().st_size
    with path.open("rb") as f:
        def read(o,n):
            assert 0<n<=m.LIMIT and 0<=o<=size-n
            f.seek(o);b=f.read(n);assert len(b)==n;return b
        header=read(0,127);bounds=[v/1e7 for v in struct.unpack_from("<iiii",header,102)]
        assert bounds[0]<=-73 and bounds[1]<=-33 and bounds[2]>=-35 and bounds[3]>=5,("national bounds",bounds)
        archive=m.Archive(read,size);failures=[];report={}
        metadata=json.loads(m.decompress(read(*archive.meta),archive.internal))
        layers=verify_schema(metadata)
        for kind,(uf,city,lat,lng) in samples():
            result={}
            for z in (11,13,15):
                x,y=m.xy(lat,lng,z);tiles=[archive.get(z,x,y)]
                if not tiles[0] or not tiles[0].get("roads"):tiles.extend(archive.get(z,x+dx,y+dy) for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)))
                result[str(z)]=sum((tile or {}).get("roads",0) for tile in tiles)
            key=uf+':'+city
            if result["15"]==0:failures.append(key)
            report[key]={'kind':kind,'road_counts':result}
        poi_report={}
        original=m.layer_counts
        def count_names(data):
            for field,w,layer in m.protobuf(data):
                if field!=3 or w!=2:continue
                fields=list(m.protobuf(layer))
                if (1,2,b'poi') not in fields:continue
                keys=[v for k,t,v in fields if k==3 and t==2]
                values=[v for k,t,v in fields if k==4 and t==2]
                for k,t,feature in fields:
                    if k!=2 or t!=2:continue
                    props=list(m.protobuf(feature))
                    geom=next((v for a,b,v in props if a==3),0)
                    for a,b,tags in props:
                        if a!=2 or b!=2:continue
                        i=0
                        while i<len(tags):
                            key,i=m.varint(tags,i)
                            val,i=m.varint(tags,i)
                            if keys[key]!=b'name':continue
                            for field,wire,value in m.protobuf(values[val]):
                                if field==1 and wire==2 and value.strip():names.add(value);kinds.add(geom)
            return original(data)
        m.layer_counts=count_names
        for city,lat,lon in [('Petrolina',-9.3891,-40.5031),('Juazeiro',-9.4167,-40.5033)]:
            names=set();kinds=set()
            x,y=m.xy(lat,lon,15)
            for dx in range(-1,2):
                for dy in range(-1,2):archive.get(15,x+dx,y+dy)
            poi_report[city]={'distinct_names':len(names),'geometry':sorted(kinds)}
            assert names and kinds=={1,3}
        m.layer_counts=original
        print(json.dumps({"poi_samples":poi_report,"bounds":bounds,"archive_bytes":size,"layers":layers,"osm_attribution_verified":True,"city_samples":report,"failures":failures,"activation":False},ensure_ascii=False))
        assert not failures,"missing capital or interior road samples"
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--self-test",action="store_true");a.add_argument("--archive");args=a.parse_args()
    if args.self_test:
        m.self_test();schema_self_test();assert len(samples())==41;print("NATIONAL_VECTOR_MATRIX_SYNTHETIC_QA_OK")
    else:
        assert args.archive;verify(args.archive)
