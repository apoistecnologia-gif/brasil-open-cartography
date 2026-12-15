#!/usr/bin/env python3
"""CNES candidate read-only worker; not an HTTP listener or an operational release.
The gateway must independently authenticate and verify the index digest before use.
Original coordinate text is retained; no output grants ride eligibility.
"""
import json
import pathlib
import re
import sqlite3
import sys
import time
import unicodedata
from decimal import Decimal, InvalidOperation

SOURCE = "CNES_DATASUS_V1"
SOURCE_URL = "https://dadosabertos.saude.gov.br/dataset/cnes-cadastro-nacional-de-estabelecimentos-de-saude"

def require(ok, code="cnes_contract"):
    if not ok:
        raise ValueError(code)

def normalized(value):
    return " ".join("".join(c for c in unicodedata.normalize("NFKD",value.casefold()) if not unicodedata.combining(c)).split())

def lookup(index,request):
    require(type(request) is dict and set(request)=={"q","municipality","limit"})
    q,mun,limit=(request[k] for k in ("q","municipality","limit"))
    require(type(q) is str and 3<=len(q.strip())<=120 and not any(unicodedata.category(c).startswith("C") for c in q))
    require(type(mun) is str and re.fullmatch(r"[0-9]{6}",mun) is not None and type(limit) is int and 1<=limit<=20)
    normalized_q=normalized(q)
    tokens=re.findall(r"[a-z0-9]+",normalized_q)
    require(1<=len(tokens)<=12)
    phrase=" AND ".join('"'+t+'"' for t in tokens)
    upa=normalized_q in ("upa","upa 24h","unidade de pronto atendimento") or normalized_q.startswith(("upa ","unidade de pronto atendimento "))
    # Alias evidence is scoped by the identity and municipality before the cap.
    # A category alone never establishes that a facility is a UPA.
    require(index.is_absolute() and not index.is_symlink() and index.is_file())
    deadline=time.monotonic()+1.5
    with sqlite3.connect(index.resolve().as_uri()+"?mode=ro&immutable=1",uri=True) as db:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.set_progress_handler(lambda: int(time.monotonic()>deadline),1000)
        records=db.execute("""
            WITH candidates AS (
                SELECT p.id,0 priority FROM alias_names a JOIN places p ON p.id=a.place_id
                WHERE alias_names MATCH :phrase AND p.municipality=:mun
                UNION ALL
                SELECT p.id,1 priority FROM names n JOIN places p ON p.id=n.rowid
                WHERE names MATCH :phrase AND p.municipality=:mun
            ), ranked AS (SELECT id,MIN(priority) priority FROM candidates GROUP BY id)
            SELECT p.*,r.priority FROM ranked r JOIN places p ON p.id=r.id
            WHERE p.geometry_state='brazil_bbox_unverified'
              AND p.disabled_original=''
              AND (NOT :upa OR r.priority=0 OR
                   (CAST(p.category AS INTEGER) IN (20,21,73) AND
                    (lower(p.name) LIKE 'upa %' OR lower(p.name)='upa' OR
                     lower(p.name) LIKE '%unidade de pronto atendimento%')))
            ORDER BY r.priority,p.cnes LIMIT :lim
        """,dict(phrase=phrase,mun=mun,upa=int(upa),lim=limit)).fetchall()
        out=[]
        for r in records:
            original_id=r["cnes"] or ""
            require(re.fullmatch(r"[0-9]{1,7}",original_id) is not None and r["municipality"]==mun,"cnes_identity")
            canonical_id=original_id.zfill(7)
            # Numeric source encoding may omit leading zeroes. Only accept the
            # canonical seven-digit identity if the independent unit key agrees.
            if original_id!=canonical_id:
                require(r["unit"]==mun+canonical_id,"cnes_unit_identity")
            require(type(r["lat_original"]) is str and type(r["lon_original"]) is str,"cnes_coordinate_type")
            try:
                lat,lng=Decimal(r["lat_original"].strip()),Decimal(r["lon_original"].strip())
                require(lat.is_finite() and lng.is_finite() and -34<=lat<=6 and -74<=lng<=-28,"cnes_coordinate_range")
            except InvalidOperation:
                raise ValueError("cnes_coordinate_decimal") from None
            require(type(r["name"]) is str and 0<len(r["name"].strip())<=300,"cnes_name")
            out.append({
                "place_id":"cnes:"+canonical_id,"source":SOURCE,"source_url":SOURCE_URL,
                "cnes":canonical_id,"cnes_original":original_id,"municipality":mun,"name":r["name"],"category_code":r["category"],
                "street":r["street"],"number":r["number"],"district":r["district"],"postcode":r["postcode"],
                "latitude_original":r["lat_original"],"longitude_original":r["lon_original"],
                "match_evidence":"verified_alias" if r["priority"]==0 else "source_name",
                "cadastral_status_verified":False,"territorial_verified":False,
                "candidate":True,"eligible_for_ride":False,"requires_confirmation":True,
            })
        require(len(out)<=limit and len({r["place_id"] for r in out})==len(out),"cnes_duplicate_identity")
        return out

def main():
    require(len(sys.argv)==2)
    raw=sys.stdin.buffer.read(4097)
    require(len(raw)<=4096)
    rows=lookup(pathlib.Path(sys.argv[1]),json.loads(raw))
    payload=json.dumps(rows,ensure_ascii=False,separators=(",",":")).encode()
    require(len(payload)<=65536)
    sys.stdout.buffer.write(payload)

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        allowed={"cnes_contract","cnes_identity","cnes_unit_identity","cnes_coordinate_type","cnes_coordinate_range","cnes_coordinate_decimal","cnes_name","cnes_duplicate_identity"}
        code=str(exc) if type(exc) is ValueError and str(exc) in allowed else type(exc).__name__
        if not re.fullmatch(r"[A-Za-z_]+",code): code="unknown"
        sys.stderr.write("CNES_READONLY_REJECTED:"+code+"\n")
        sys.exit(1)
