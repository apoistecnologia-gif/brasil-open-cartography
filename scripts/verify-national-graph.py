#!/usr/bin/env python3
"""Independent open-data Valhalla route smoke/geometry QA; no application code."""
import argparse,json,math,pathlib,urllib.request
def need(ok,msg):
    if not ok:raise ValueError(msg)
def finite(v):return type(v) in (int,float) and math.isfinite(v)
def point(p):return len(p)==2 and all(finite(v) for v in p) and -34<=p[0]<=6 and -74<=p[1]<=-28
def meters(a,b):
    x=math.sin(math.radians(b[0]-a[0])/2)**2+math.cos(math.radians(a[0]))*math.cos(math.radians(b[0]))*math.sin(math.radians(b[1]-a[1])/2)**2
    return 12742017.6*math.asin(math.sqrt(max(0,min(1,x))))
def decode(s):
    need(isinstance(s,str) and 0<len(s)<=2000000,"shape boundary")
    i=0;lat=lon=0;out=[]
    def var():
        nonlocal i
        value=0
        for shift in range(0,35,5):
            need(i<len(s),"truncated shape")
            n=ord(s[i])-63;i+=1
            need(0<=n<=63,"shape byte")
            value|=(n&31)<<shift
            if n<32:return ~(value>>1) if value&1 else value>>1
        raise ValueError("shape overflow")
    while i<len(s):
        lat+=var();lon+=var();p=(lat/1000000,lon/1000000)
        need(point(p),"shape outside Brazil bounds");out.append(p)
    need(len(out)>=2,"empty shape")
    return out
def cases(rows):
    capitals=[r for k,r in rows if k=="capital"];interior=[r for k,r in rows if k=="interior"]
    need(len(capitals)==27 and len(interior)==14,"sample matrix")
    result=[(uf+" "+city,[(lat,lon),(lat+.006,lon+.005)]) for uf,city,lat,lon in capitals]
    result += [("PE-BA",[(-9.3891,-40.5031),(-9.4167,-40.5033)]),("PI-PE",[(-7.0769,-41.4667),(-9.3891,-40.5031)]),("SP-RJ",[(-23.5505,-46.6333),(-22.9068,-43.1729)]),("PR-SC",[(-25.4284,-49.2733),(-27.5949,-48.5482)]),("GO-DF",[(-16.6869,-49.2648),(-15.7942,-47.8822)]),("RO-AC",[(-8.7608,-63.8999),(-9.97499,-67.8243)])]
    for i in range(0,len(interior),2):
        a,b=interior[i:i+2];result.append((a[0]+" "+a[1]+" - "+b[1],[tuple(a[2:]),tuple(b[2:])]))
    result.append(("PI-PE multi-stop",[tuple(interior[0][2:]),(-7.0769,-41.4667),(-9.3891,-40.5031)]))
    need(len(result)==41 and all(all(point(p) for p in pts) for _,pts in result),"route samples")
    return result
def verify(points,raw):
    t=raw["trip"];need(t["status"]==0 and t["units"]=="kilometers" and len(t["legs"])==len(points)-1,"trip identity")
    km=sec=0;prev=None;steps=0
    for i,l in enumerate(t["legs"]):
        shape=decode(l["shape"])
        start_m=meters(shape[0],points[i]);end_m=meters(shape[-1],points[i+1])
        need(start_m<=150 and end_m<=150,f"endpoint snap leg {i}: start={start_m:.2f}m end={end_m:.2f}m")
        if prev is not None:need(meters(prev,shape[0])<=2,f"continuity leg {i}: gap={meters(prev,shape[0]):.3f}m")
        prev=shape[-1]
        s=l["summary"];d=s["length"];duration=s["time"]
        need(finite(d) and d>0 and finite(duration) and duration>0,"distance/duration")
        geom=sum(meters(a,b) for a,b in zip(shape,shape[1:]))
        need(geom>=1 and abs(geom-d*1000)<=max(150,geom*.1),f"shape distance leg {i}: geometry={geom:.2f}m summary={d*1000:.2f}m")
        ms=l["maneuvers"];need(isinstance(ms,list) and len(ms)>0,"maneuvers")
        idx=-1
        for m in ms:
            q=m["begin_shape_index"];need(type(q) is int and idx<=q<len(shape) and q>=0 and isinstance(m["instruction"],str) and bool(m["instruction"].strip()),"maneuver")
            idx=q;steps+=1
        km+=d;sec+=duration
    s=t["summary"];need(finite(s["length"]) and finite(s["time"]) and abs(km-s["length"])<=max(.01,km*.001) and abs(sec-s["time"])<=max(2,sec*.001),"summary")
    return {"km":km,"seconds":sec,"steps":steps}
def main(matrix,out):
    results=[]
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for label,pts in cases(json.loads(matrix.read_text())):
        row={"label":label,"ok":False}
        try:
            url="http://127.0.0.1:19458/route"
            body={"locations":[{"lat":lat,"lon":lon,"type":"break"} for lat,lon in pts],"costing":"auto","units":"kilometers","shape_format":"polyline6","language":"pt-BR"}
            req=urllib.request.Request(url,data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
            with opener.open(req,timeout=30) as res:
                need(res.status==200 and res.geturl()==url,"http")
                data=res.read(16000001);need(len(data)<=16000000,"response bound")
            row.update(verify(pts,json.loads(data)),ok=True)
        except Exception as exc:
            row["error"]=type(exc).__name__
            row["reason"]=str(exc)[:180] if isinstance(exc,ValueError) else ("HTTP "+str(exc.code) if hasattr(exc,"code") else type(exc).__name__)
        results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
    out.write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n")
    print("GRAPH_ROUTE_QA_SUMMARY",json.dumps({"passed":sum(r["ok"] for r in results),"failed":sum(not r["ok"] for r in results)}),flush=True)
    return all(r["ok"] for r in results)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--matrix",type=pathlib.Path,required=True);p.add_argument("--output",type=pathlib.Path);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:
        need(len(cases(json.loads(a.matrix.read_text())))==41,"matrix")
        need(abs(meters((0,0),(0,1))-111195)<5,"geometry")
        need(decode("~bidP~~khkAA?")==[(-9.,-40.),(-8.999999,-40.)],"polyline6")
        try:decode("??A?")
        except ValueError:pass
        else:raise ValueError("out-of-country shape accepted")
        try:decode("?")
        except ValueError:pass
        else:raise ValueError("invalid shape accepted")
        print("GRAPH_SYNTHETIC_QA_OK")
    else:
        need(a.output is not None,"output required")
        raise SystemExit(0 if main(a.matrix,a.output) else 2)
