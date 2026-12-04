"""Produce a native-DIMENSION fixture or check an existing editable DXF."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys


def load_engine():
    # Works from skills/ and from a mirrored .agents/skills/ directory.
    for root in Path(__file__).resolve().parents:
        lib = root / "runtime" / "interop-site"
        if (lib / "ezdxf").is_dir():
            sys.path.insert(0, str(lib))
            break
    import ezdxf
    return ezdxf


def sample(engine, path):
    if path.suffix.lower() != ".dxf":
        raise ValueError("Use a new .dxf destination")
    doc = engine.new("R2010", setup=True)
    doc.units = 4
    for name, color, weight in [("A-WALL", 7, 35), ("A-OPEN", 4, 18), ("A-DIMS", 3, 18)]:
        doc.layers.new(name, dxfattribs={"color": color, "lineweight": weight})
    doc.dimstyles.new("AJ-1-100", dxfattribs={"dimtxt": 2.5, "dimasz": 2.0,
                                               "dimscale": 100, "dimdec": 0, "dimlfac": 1})
    space = doc.modelspace()
    for x, y in [(0, 0), (200, 200)]:
        r, t = 8000 - x, 4200 - y
        space.add_lwpolyline([(3000, y), (x, y), (x, t), (r, t), (r, y), (3900, y)],
                             dxfattribs={"layer": "A-WALL"})
    for x in (3000, 3900):
        space.add_line((x, 0), (x, 200), dxfattribs={"layer": "A-OPEN"})
    for a,b,base in [(0,8000,(0,-1400)),(0,3000,(0,-650)),(3000,3900,(0,-650)),(3900,8000,(0,-650))]:
        dim=space.add_linear_dim(base=base,p1=(a,0),p2=(b,0),dimstyle="AJ-1-100",dxfattribs={"layer":"A-DIMS"})
        dim.render()
    space.add_linear_dim(base=(-650,0),p1=(0,0),p2=(0,4200),angle=90,
                         dimstyle="AJ-1-100",dxfattribs={"layer":"A-DIMS"}).render()
    space.dxf.extmin=(-1000,-1700,0)
    space.dxf.extmax=(8500,4650,0)
    doc.set_modelspace_vport(height=10500, center=(3700,1300))
    # Exclusive creation keeps another user's drawing intact, including on a retry.
    with path.open("x", encoding=doc.output_encoding, errors="dxfreplace") as stream:
        doc.write(stream)


def audit(engine, path, unit, targets, required_layers, expected_count):
    if path.suffix.lower() != ".dxf":
        raise ValueError("Provide the editable DXF exported from the target drawing")
    if any(not math.isfinite(v) or v <= 0 for v in targets) or expected_count < 0:
        raise ValueError("Dimension anchors must be finite positive millimetres; count must be nonnegative")
    doc=engine.readfile(path)
    errors=[]; review=[]; layouts={}; dimensions=[]; lengths=[]; used=set()
    if doc.units != unit:
        errors.append(f"$INSUNITS is {doc.units}, expected {unit}")
    for layout in doc.layouts:
        kinds=Counter(); local_dims=0
        for ent in layout:
            layer=ent.dxf.layer
            used.add(layer.casefold())
            kinds[ent.dxftype()]+=1
            if ent.dxftype()!="DIMENSION":
                continue
            local_dims+=1
            handle=ent.dxf.handle
            tag=f"{layout.name} / {handle}"
            style=ent.dxf.get("dimstyle","Standard")
            text=ent.dxf.get("text","<>")
            block=ent.dxf.get("geometry","")
            if style not in doc.dimstyles:errors.append(f"{tag}: style {style!r} missing")
            if layer not in doc.layers:errors.append(f"{tag}: layer {layer!r} missing")
            elif doc.layers.get(layer).is_off() or doc.layers.get(layer).is_frozen():
                review.append(f"{tag}: dimension on disabled layer {layer}")
            if not block or block not in doc.blocks or len(doc.blocks[block])==0:
                review.append(f"{tag}: missing rendered dimension geometry")
            if text==" " or (text and "<>" not in text):
                review.append(f"{tag}: suppressed or manually replaced measurement {text!r}")
            effective={}
            if style in doc.dimstyles:
                override=ent.override()
                for key,default in (("dimlfac",1.),("dimtxt",2.5),("dimscale",1.)):
                    value=float(override.get(key,default))
                    effective[key]=value
                    if not math.isfinite(value) or (key!="dimscale" and value<=0) or (key=="dimscale" and value<0):
                        errors.append(f"{tag}: invalid {key}")
                if not math.isclose(effective["dimlfac"],1.,rel_tol=1e-8):
                    review.append(f"{tag}: measurement display multiplier DIMLFAC={effective['dimlfac']:g}; check displayed text against geometry")
            amount=None
            if ent.dimtype in (0,1):
                amount=float(ent.get_measurement())
                if not math.isfinite(amount) or amount<=0:
                    errors.append(f"{tag}: zero or invalid linear measurement")
                    amount=None
                elif layout.name.casefold()=="model" and doc.units:
                    from ezdxf.units import conversion_factor
                    try:lengths.append(amount*conversion_factor(doc.units,4))
                    except (ValueError,TypeError):review.append(f"{tag}: DXF unit conversion unavailable")
            dimensions.append({"layout":layout.name,"handle":handle,"style":style,"layer":layer,"linear_measurement":amount,"effective_style":effective})
        layouts[layout.name]={"entity_types":dict(kinds),"direct_dimensions":local_dims}
    if len(dimensions)<expected_count:errors.append(f"{len(dimensions)} top-level dimensions; expected at least {expected_count}")
    for expected in targets:
        if not any(math.isclose(expected,v,rel_tol=1e-8,abs_tol=.01) for v in lengths):
            errors.append(f"Expected model-space linear dimension {expected:g} mm not found")
    for layer in required_layers:
        if layer.casefold() not in used:errors.append(f"Required layer without direct entities: {layer}")
    check=doc.audit()  # in memory only; never write back to the inspected source
    errors.extend("DXF audit: "+str(issue.message) for issue in check.errors)
    review.extend("DXF in-memory fix: "+str(issue.message) for issue in check.fixes)
    return {"status":"failed" if errors else "review" if review else "passed","units_code":int(doc.units),
            "engine":engine.__version__,"layouts":layouts,"dimensions":dimensions,"errors":errors,"review":review,
            "scope":"Direct entities in model and paper layouts. Block definitions, viewport-specific overrides, rendered text collisions and printed scales need separate review."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("sample","check"))
    parser.add_argument("path",type=Path)
    parser.add_argument("--units-code",type=int,default=4)
    parser.add_argument("--expect-mm",type=float,action="append",default=[])
    parser.add_argument("--require-layer",action="append",default=[])
    parser.add_argument("--min-dimensions",type=int,default=1)
    args=parser.parse_args()
    try:
        engine=load_engine()
        if args.action=="sample":sample(engine,args.path)
        report=audit(engine,args.path,args.units_code,args.expect_mm,args.require_layer,args.min_dimensions)
    except Exception as exc:
        report={"status":"failed","errors":[str(exc)]}
    print(json.dumps(report,ensure_ascii=True,allow_nan=False))
    return {"passed":0,"review":2,"failed":1}[report["status"]]


if __name__=="__main__":sys.exit(main())
