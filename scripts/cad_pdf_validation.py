"""Physical PDF paper/ruler checks; no raster/legibility certification implied.

Parse painted vector line segments after PDF matrices, graphics-state saves and
Form XObjects. A unique deliberately colored calibration LINE is required for
scale proof; arbitrary text saying '1000' is never used as measurement evidence.
"""
from __future__ import annotations
import math
from pathlib import Path


def compose(a,b):
    return [a[0]*b[0]+a[2]*b[1],a[1]*b[0]+a[3]*b[1],a[0]*b[2]+a[2]*b[3],a[1]*b[2]+a[3]*b[3],a[0]*b[4]+a[2]*b[5]+a[4],a[1]*b[4]+a[3]*b[5]+a[5]]


def transformed(p,m):return (m[0]*p[0]+m[2]*p[1]+m[4],m[1]*p[0]+m[3]*p[1]+m[5])


def vector_lines(page,reader):
    from pypdf.generic import ContentStream
    records=[];budget=[0]
    def intersection(a,b):return [max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])]
    def rectangle(points):
        values=set(points)
        if len(values)!=4:return None
        xs=[x for x,y in values];ys=[y for x,y in values];bounds=[min(xs),min(ys),max(xs),max(ys)]
        return bounds if values=={(bounds[0],bounds[1]),(bounds[0],bounds[3]),(bounds[2],bounds[1]),(bounds[2],bounds[3])} else None
    def walk(stream,resources,initial,depth=0,inherited=None):
        if depth>12:raise ValueError('PDF Form nesting exceeds validation bound')
        if hasattr(resources,'get_object'):resources=resources.get_object()
        m=list(initial);color,width,alpha,clip,clip_known=inherited or ((0,0,0),1.,1.,[float(x) for x in page.cropbox],True)
        stack=[];segments=[];cursor=None;start=None;curved=False;pending_clip=False
        for args,op in ContentStream(stream,reader).operations:
            budget[0]+=1
            if budget[0]>1000000:raise ValueError('PDF content exceeds validation operation bound')
            if op==b'q':stack.append((m[:],color,width,alpha,clip[:],clip_known))
            elif op==b'Q':
                if not stack:raise ValueError('Unbalanced PDF graphics state')
                m,color,width,alpha,clip,clip_known=stack.pop()
            elif op==b'cm':m=compose(m,[float(x) for x in args])
            elif op==b'RG':color=tuple(round(float(x)*255) for x in args)
            elif op==b'G':color=(round(float(args[0])*255),)*3
            elif op==b'K':
                c,mg,y,k=[float(x) for x in args];color=tuple(round(255*max(0,1-x-k)) for x in (c,mg,y))
            elif op==b'w':width=float(args[0])
            elif op==b'gs':
                states=resources.get('/ExtGState',{});states=states.get_object() if hasattr(states,'get_object') else states
                gs=states.get(args[0])
                if gs:
                    gs=gs.get_object();alpha=float(gs.get('/CA',alpha))
                    if gs.get('/SMask') not in (None,'/None'):alpha=0.
            elif op==b'm':cursor=transformed([float(x) for x in args],m);start=cursor
            elif op==b'l':
                point=transformed([float(x) for x in args],m)
                if cursor is not None:segments.append((cursor,point))
                cursor=point
            elif op==b'h':
                if cursor is not None and start is not None:segments.append((cursor,start));cursor=start
            elif op==b're':
                x,y,w,h=[float(x) for x in args];p=[transformed(v,m) for v in ((x,y),(x+w,y),(x+w,y+h),(x,y+h))]
                segments+=list(zip(p,p[1:]+p[:1]));cursor=p[0];start=p[0]
            elif op in (b'c',b'v',b'y'):curved=True
            elif op in (b'W',b'W*'):pending_clip=True
            elif op in (b'S',b's',b'B',b'B*',b'b',b'b*'):
                if op in (b's',b'b',b'b*') and cursor is not None and start is not None:segments.append((cursor,start))
                if pending_clip:
                    rect=None if curved else rectangle([p for segment in segments for p in segment])
                    if rect:clip=intersection(clip,rect)
                    else:clip_known=False
                    pending_clip=False
                if not curved and alpha>=0.999:
                    for a,b in segments:
                        visible=clip_known and all(clip[0]<=p[0]<=clip[2] and clip[1]<=p[1]<=clip[3] for p in (a,b))
                        if a!=b:records.append({'start_points':list(a),'end_points':list(b),'color_rgb':list(color),'clipping_verified':visible,'lineweight_points':width*math.sqrt(abs(m[0]*m[3]-m[1]*m[2]))})
                segments=[];cursor=start=None;curved=False
            elif op in (b'n',b'f',b'F',b'f*'):
                if pending_clip:
                    rect=None if curved else rectangle([p for segment in segments for p in segment])
                    if rect:clip=intersection(clip,rect)
                    else:clip_known=False
                    pending_clip=False
                segments=[];cursor=start=None;curved=False
            elif op==b'Do':
                targets=resources.get('/XObject',{});targets=targets.get_object() if hasattr(targets,'get_object') else targets
                target=targets.get(args[0])
                if target:
                    target=target.get_object()
                    if target.get('/Subtype')=='/Form':
                        form_matrix=compose(m,[float(x) for x in target.get('/Matrix',[1,0,0,1,0,0])]);form_clip=clip;form_known=clip_known
                        if '/BBox' in target:
                            x0,y0,x1,y1=[float(x) for x in target['/BBox']];rect=rectangle([transformed(p,form_matrix) for p in ((x0,y0),(x1,y0),(x1,y1),(x0,y1))])
                            if rect:form_clip=intersection(clip,rect)
                            else:form_known=False
                        walk(target,target.get('/Resources',resources),form_matrix,depth+1,(color,width,alpha,form_clip,form_known))
        if stack:raise ValueError('Unbalanced PDF graphics state')
    walk(page.get_contents(),page.get('/Resources',{}),[1,0,0,1,0,0])
    return records


def source_ruler(source,proof):
    """Independently identify exactly one actual DXF LINE matching the proof."""
    import ezdxf
    doc=ezdxf.readfile(source);line=proof['line_mm'];matches=[]
    expected=[tuple(line[:2]),tuple(line[2:])]
    for entity in doc.modelspace().query('LINE'):
        a,b=entity.dxf.start,entity.dxf.end
        if abs(a.z)>1e-6 or abs(b.z)>1e-6:continue
        actual=[(a.x,a.y),(b.x,b.y)]
        if not (all(math.dist(x,y)<=1e-5 for x,y in zip(actual,expected)) or all(math.dist(x,y)<=1e-5 for x,y in zip(actual,reversed(expected)))):continue
        color=entity.rgb
        if color is None:
            layer=doc.layers.get(entity.dxf.layer);color=layer.rgb
            if color is None:
                from ezdxf.colors import aci2rgb
                color=aci2rgb(entity.dxf.color if entity.dxf.color not in (0,256) else layer.color)
        if list(color)==proof['color_rgb']:matches.append(entity.dxf.handle)
    return {'ok':doc.units==4 and len(matches)==1,'units':int(doc.units),'matched_handles':matches,'scope':'Unique planar LINE endpoints and true/ACI color in millimetre DXF.'}


def validate_pdf_plot(path,plot,source=None):
    import pypdf
    reader=pypdf.PdfReader(path);pages=[];ok=True
    for page in reader.pages:
        unit=float(page.get('/UserUnit',1));box=[float(x) for x in page.mediabox];crop=[float(x) for x in page.cropbox]
        rotation=int(page.get('/Rotate',0))%360
        if not math.isfinite(unit) or unit<=0 or rotation not in (0,90,180,270):raise ValueError('Unsupported PDF page unit or rotation')
        size=[(box[2]-box[0])*unit*25.4/72,(box[3]-box[1])*unit*25.4/72]
        if rotation in (90,270):size.reverse()
        paper=plot.get('paper_size_mm');paper_ok=not paper or all(abs(a-b)<=0.2 for a,b in zip(size,paper))
        crop_ok=all(abs(a-b)*unit*25.4/72<=0.2 for a,b in zip(box,crop)) if paper else True
        item={'paper_size_mm':size,'media_box_points':box,'crop_box_points':crop,'user_unit':unit,'rotation':rotation,
              'paper_verified':bool(paper) and paper_ok and crop_ok,'paper_matches':paper_ok,'crop_matches_media':crop_ok,
              'physical_scale_verified':False}
        proof=plot.get('scale_proof')
        if proof:
            line=proof['line_mm'];expected=math.hypot(line[2]-line[0],line[3]-line[1])/plot['scale_denominator']
            candidates=[]
            for r in vector_lines(page,reader):
                if r['color_rgb']!=proof['color_rgb']:continue
                a,b=r['start_points'],r['end_points'];length=math.dist(a,b)*unit*25.4/72
                # A ruler outside the page/crop cannot establish printed length.
                inside=all(crop[0]<=p[0]<=crop[2] and crop[1]<=p[1]<=crop[3] for p in (a,b))
                candidates.append({**r,'length_mm':length,'within_crop':inside,'matches_length':abs(length-expected)<=proof['tolerance_mm']})
            source_result=source_ruler(source,proof) if source and Path(source).suffix.lower()=='.dxf' else {'ok':False,'reason':'A readback DXF is required to independently identify the model ruler.'}
            ruler_ok=len(candidates)==1 and candidates[0]['within_crop'] and candidates[0]['clipping_verified'] and candidates[0]['matches_length'] and source_result['ok']
            item.update(expected_ruler_length_mm=expected,scale_denominator=plot['scale_denominator'],ruler_candidates=candidates,
                        source_ruler=source_result,physical_scale_verified=bool(ruler_ok),tolerance_mm=proof['tolerance_mm'])
            ok=ok and ruler_ok
        ok=ok and paper_ok and crop_ok;pages.append(item)
    return {'ok':bool(pages) and ok,'pages':pages,'fixed_scale_requested':plot['mode']=='fixed',
            'physical_scale_verified':bool(pages) and all(p['physical_scale_verified'] for p in pages),
            'visual_layout_verified':False,
            'scope':'PDF paper and unique stroked vector calibration-line length after CTM/UserUnit/Form transforms, rectangular clips checked; unsupported clip shapes fail proof. Not glyph, later occlusion or whole-sheet visual certification.'}
