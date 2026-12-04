"""Prepare a new millimetre DXF paper layout and measure its viewport scale."""
import math
from pathlib import Path
from core.task_jobs import ordinary
from core.spatial_exchange import sha, label, number
PAPERS={'A1':(841.,594.),'A2':(594.,420.),'A3':(420.,297.),'A4':(297.,210.)}


def engine():
    import ezdxf
    return ezdxf


def input_file(value):
    path = ordinary(Path(value).absolute())
    if path.suffix.lower()!='.dxf' or not path.is_file() or path.stat().st_size > 256*1024*1024:
        raise ValueError('Select an existing DXF of at most 256 MiB')
    return path


def check(dxf_path, layout_name, scale_denominator):
    path = input_file(dxf_path)
    expected = number(scale_denominator)
    if not 1 <= expected <= 1000:
        raise ValueError('Use a scale denominator from 1 to 1000')
    before = sha(path)
    doc = engine().readfile(path)
    layout = doc.layouts.get(layout_name)
    if layout.name.casefold()=='model':
        raise ValueError('Select a paper layout')
    settings = layout.dxf_layout.dxf
    issues = []
    if doc.units!=4:
        issues.append('MODEL_UNITS_NOT_MM')
    if settings.plot_paper_units!=1:
        issues.append('PAPER_UNITS_NOT_MM')
    if not math.isclose(settings.scale_numerator,1.) or not math.isclose(settings.scale_denominator,1.):
        issues.append('PAPER_PLOT_NOT_1_TO_1')
    if settings.plot_type!=5:
        issues.append('PLOT_AREA_NOT_LAYOUT')
    views = []
    for viewport in layout.query('VIEWPORT'):
        if viewport.dxf.id==1:
            continue
        if viewport.dxf.height<=0:
            raise ValueError('Viewport paper height is zero')
        actual = viewport.dxf.view_height/viewport.dxf.height
        locked = bool(viewport.dxf.flags & 16384)
        active = viewport.dxf.status>0
        if not math.isfinite(actual) or not math.isclose(actual,expected,rel_tol=1e-8,abs_tol=1e-8):
            issues.append('VIEWPORT_SCALE_MISMATCH')
        if not locked:
            issues.append('VIEWPORT_UNLOCKED')
        if not active:
            issues.append('VIEWPORT_INACTIVE')
        if viewport.dxf.flags & 1:
            issues.append('PERSPECTIVE_VIEWPORT_REQUIRES_SEPARATE_REVIEW')
        views.append({'handle':viewport.dxf.handle,'scale_denominator':actual,
                      'locked':locked,'active':active,'paper_size_mm':[viewport.dxf.width,viewport.dxf.height]})
    if not views:
        issues.append('NO_MODEL_VIEWPORT')
    if sha(path)!=before:
        raise ValueError('DXF changed during inspection')
    return {'ok':not issues,'file_sha256':before,'layout':layout.name,
            'paper_size_mm':[settings.paper_width,settings.paper_height],
            'viewports':views,'issues':issues,'printed_pdf_scale_verified':False,
            'scope':'Saved DXF paper/layout and viewport parameters. Reopen the DWG/DXF and measure an exported PDF with the actual plot device separately.'}


def create(dxf_path, output_path, layout_name, scale_denominator, center_mm,
           title='Architectural drawing', allow_crop=False, confirmed=False, paper_format='A3'):
    if confirmed is not True:
        raise ValueError('Confirm creation of a new layout copy')
    source = input_file(dxf_path)
    target = ordinary(Path(output_path).absolute())
    if target.suffix.lower()!='.dxf' or target.exists():
        raise ValueError('Use a new DXF output path')
    label(layout_name)
    label(title)
    if paper_format not in PAPERS:
        raise ValueError('Choose A1, A2, A3 or A4 paper')
    paper_width,paper_height=PAPERS[paper_format]
    if len(title)>(paper_width-160)/5:
        raise ValueError('Shorten the title to fit the selected paper title block')
    scale = number(scale_denominator)
    if not 1 <= scale <= 1000 or not isinstance(center_mm,list) or len(center_mm)!=2:
        raise ValueError('Use scale 1..1000 and a two-coordinate model-space centre')
    center = [number(x) for x in center_mm]
    original = sha(source)
    api = engine()
    doc = api.readfile(source)
    if doc.units!=4:
        raise ValueError('Prepare actual millimetre model geometry before paper layout')
    if layout_name in doc.layouts.names():
        raise ValueError('Choose a new layout name')
    from ezdxf import bbox
    bounds = bbox.extents(doc.modelspace())
    if not bounds.has_data:
        raise ValueError('The source model space is empty')
    if abs(bounds.extmax.z-bounds.extmin.z) > .001:
        raise ValueError('Prepare a planar drawing before this top-view layout')
    viewport_size = [paper_width-40.,paper_height-70.]
    window_min = [center[i]-viewport_size[i]*scale/2 for i in range(2)]
    window_max = [center[i]+viewport_size[i]*scale/2 for i in range(2)]
    cropped = any(bounds.extmin[i]<window_min[i]-.01 or bounds.extmax[i]>window_max[i]+.01 for i in range(2))
    if cropped and not allow_crop:
        raise ValueError('The model drawing exceeds this viewport; choose a suitable scale/centre or explicitly request a detail crop')
    layout = doc.layouts.new(layout_name)
    layout.page_setup(size=(paper_width,paper_height),margins=(0,0,0,0),units='mm',scale=(1,1),device='None')
    layout.set_plot_type(5)
    layout.print_lineweights(True)
    for name,weight,plot in [('AJ-PAPER-SHEET',25,True),('AJ-PAPER-ANNO',18,True),('AJ-PAPER-VPORT',13,False)]:
        if name in doc.layers:
            raise ValueError('A paper helper layer already exists; review the existing sheet setup')
        doc.layers.new(name,dxfattribs={'color':7,'lineweight':weight,'plot':int(plot)})
    layout.add_lwpolyline([(10,10),(paper_width-10,10),(paper_width-10,paper_height-10),(10,paper_height-10)],close=True,dxfattribs={'layer':'AJ-PAPER-SHEET'})
    layout.add_lwpolyline([(10,40),(paper_width-10,40)],dxfattribs={'layer':'AJ-PAPER-SHEET'})
    layout.add_text(title,dxfattribs={'height':5,'layer':'AJ-PAPER-ANNO','insert':(18,27)})
    layout.add_text('1:'+format(scale,'g'),dxfattribs={'height':3.5,'layer':'AJ-PAPER-ANNO','insert':(paper_width-72,25)})
    layout.add_line((18,17),(48,17),dxfattribs={'layer':'AJ-PAPER-ANNO'})
    layout.add_text(format(30*scale,'g')+' model mm / 30 paper mm',
                    dxfattribs={'height':2.5,'layer':'AJ-PAPER-ANNO','insert':(54,16)})
    viewport = layout.add_viewport(center=(paper_width/2,paper_height/2+15),size=viewport_size,view_center_point=center,
                                   view_height=viewport_size[1]*scale,
                                   dxfattribs={'layer':'AJ-PAPER-VPORT','view_twist_angle':0})
    viewport.dxf.flags |= 16384
    doc.layouts.set_active_layout(layout_name)
    doc.header['$TILEMODE'] = 0
    if sha(source)!=original:
        raise ValueError('Source drawing changed before export')
    with target.open('x',encoding=doc.output_encoding,errors='dxfreplace') as stream:
        doc.write(stream)
    result = check(target,layout_name,scale)
    if sha(source)!=original:
        raise ValueError('Source drawing changed during export; review the output copy')
    result.update(source_sha256=original,source_preserved=True,output_path=str(target),
                  crop_requested=allow_crop,model_extents_outside_viewport=cropped,
                  requested_plot_device='None',plot_device_verified=False)
    return result
