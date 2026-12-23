"""Generate offline 3MF parser fixtures. All geometry is synthetic. No machine commands."""
import csv
import json
import sys
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal
from math import ceil
from pathlib import Path

HERE = Path(__file__).resolve().parent

def read_csv(name):
    with (HERE / name).open(encoding="utf-8", newline="") as src:
        return list(csv.DictReader(src))

def verify():
    plates = read_csv("plates.csv")
    spools = read_csv("spools.csv")
    assert len(plates) == 12 and len(spools) == 5
    for i, p in enumerate(plates, start=1):
        assert int(p["plate"]) == i
        assert int(p["reserve_g"]) == ceil(Decimal(p["estimate_g"]) * Decimal("1.08") + 3)
    for spool in spools:
        assert int(spool["gross_g"]) - int(spool["tare_g"]) == int(spool["net_g"])
    for rows, grams, reserve, seconds in [(plates[:-1], "1081.47", 1209, 275877), (plates, "1110.57", 1244, 290404)]:
        assert sum(Decimal(p["estimate_g"]) for p in rows) == Decimal(grams)
        assert sum(int(p["reserve_g"]) for p in rows) == reserve
        assert sum(int(p["duration_s"]) for p in rows) == seconds
    allocation = [[1, 5], [6], [10], [11], [2, 3, 4, 7, 8, 9]]
    assert sorted(n for group in allocation for n in group) == list(range(1, 12))
    for spool, jobs in zip(spools, allocation):
        rows = [plates[n - 1] for n in jobs]
        assert all(spool["colour"] == p["colour"] and spool["material"] == p["material"] for p in rows)
        assert sum(int(p["reserve_g"]) for p in rows) <= int(spool["net_g"])
    print("Verified 12 plate estimates, 5 sample weights and the 11-plate allocation.")

def xml(node):
    return ET.tostring(node, encoding="utf-8", xml_declaration=True)

def add(parent, **values):
    for key, value in values.items():
        ET.SubElement(parent, "metadata", key=key, value=str(value))

def build(out, name, sliced):
    # Synthetic local-only examples. The tetrahedra do not correspond to the estimates.
    types = ET.Element("Types", xmlns="http://schemas.openxmlformats.org/package/2006/content-types")
    for ext, mime in [("rels","application/vnd.openxmlformats-package.relationships+xml"),
                      ("model","application/vnd.ms-package.3dmanufacturing-3dmodel+xml"),
                      ("config","application/octet-stream"), ("gcode", "text/plain")]:
        ET.SubElement(types, "Default", Extension=ext, ContentType=mime)
    rels = ET.Element("Relationships", xmlns="http://schemas.openxmlformats.org/package/2006/relationships")
    ET.SubElement(rels, "Relationship", Id="r1", Target="/3D/3dmodel.model",
                  Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel")
    model = ET.Element("model", unit="millimeter", xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02")
    ET.SubElement(model, "metadata", name="Title").text = "TEST ONLY - no printable toolpath"
    resources = ET.SubElement(model, "resources")
    buildlist = ET.SubElement(model, "build")
    layout, info = ET.Element("config"), ET.Element("config")
    header = ET.SubElement(info, "header")
    ET.SubElement(header, "header_item", key="OrcaSlicer-Version", value="2.4.2")
    settings = dict(printer_model="Demo FDM", nozzle_diameter=["0.4"],
                    filament_type=["PETG","PETG"], filament_colour=["#111111","#EEEEEE"])
    files = {"[Content_Types].xml": xml(types), "_rels/.rels": xml(rels),
             "Metadata/project_settings.config": json.dumps(settings).encode()}
    for n in (1, 2):
        obj = ET.SubElement(resources, "object", id=str(n), type="model")
        mesh = ET.SubElement(obj, "mesh")
        points = ET.SubElement(mesh, "vertices")
        for (x,y,z) in [(0,0,0), (n+1,0,0), (0,n+1,0), (0,0,n+1)]:
            ET.SubElement(points, "vertex", x=str(x), y=str(y), z=str(z))
        faces = ET.SubElement(mesh, "triangles")
        for (a,b,c) in [(0,2,1), (0,1,3), (0,3,2), (1,2,3)]:
            ET.SubElement(faces, "triangle", v1=str(a), v2=str(b), v3=str(c))
        ET.SubElement(buildlist, "item", objectid=str(n), transform=f"1 0 0 0 1 0 0 0 1 {n*10} 0 0")
        add(ET.SubElement(layout, "object", id=str(n)), name=f"Sample {n}", extruder=1)
    for n in (1, 2):
        path = f"Metadata/plate_{n}.gcode" if n in sliced else ""
        plate = ET.SubElement(layout, "plate")
        add(plate, plater_id=n, plater_name=f"Demo {n}", gcode_file=path)
        add(ET.SubElement(plate, "model_instance"), object_id=n, instance_id=0)
        if not path:
            continue
        grams, seconds = ("12.50", 1800) if n==1 else ("20.00", 3600)
        entry = ET.SubElement(info, "plate")
        add(entry, index=n, prediction=seconds, weight=grams)
        ET.SubElement(entry, "filament", id="1", type="PETG", color="#111111",
                      used_g=grams if n==1 else "15.00")
        if n==2:
            ET.SubElement(entry, "filament", id="2", type="PETG", color="#EEEEEE", used_g="5.00")
        files[path] = (f"; SIMULATION ONLY - NOT A PRINT FILE\n; total filament used [g] = {grams}\n"
                       f"; estimated printing time (normal mode) = {seconds//60}m 0s\n").encode()
    files.update({"3D/3dmodel.model": xml(model), "Metadata/model_settings.config": xml(layout),
                  "Metadata/slice_info.config": xml(info)})
    with zipfile.ZipFile(out/name, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for path, data in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(path, date_time=(2020,1,1,0,0,0)), data, compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(out/name) as z:
        assert not z.testzip()
        assert len(ET.fromstring(z.read("Metadata/slice_info.config")).findall("plate")) == len(sliced)
        for f in z.namelist():
            if f.endswith(".gcode"):
                assert all(line.startswith(b";") for line in z.read(f).splitlines())
        print(f"Verified {name}")

if __name__ == "__main__":
    verify()
    out = Path(sys.argv[1]) if len(sys.argv)>1 else HERE/"generated"
    out.mkdir(exist_ok=True, parents=True)
    for name, items in [("unsliced.3mf", set()), ("partial.3mf", {1}), ("estimated.3mf", {1,2})]:
        build(out, name, items)
