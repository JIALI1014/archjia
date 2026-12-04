"""Read-only PPTX picture preflight. Python standard library, offline."""
import argparse
import io
import json
import math
import posixpath
import struct
import sys
import zipfile
from pathlib import Path
from urllib.parse import unquote
import xml.etree.ElementTree as ET

NS = {
    'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
}
RID = '{' + NS['r'] + '}'
LIMIT = 512 * 1024 * 1024


def page_set(value):
    pages = set()
    for item in value.split(',') if value else []:
        first, sep, last = item.partition('-')
        lo, hi = int(first), int(last if sep else first)
        if lo < 1 or hi < lo or hi > 10000:
            raise ValueError('Invalid 1-based drawing page or range')
        pages.update(range(lo, hi + 1))
    return pages


def raster_size(data):
    """Read PNG/JPEG sizes from a bounded header. Other formats need a visual check."""
    if data.startswith(b'\x89PNG\r\n\x1a\n') and data[12:16] == b'IHDR':
        return struct.unpack('>II', data[16:24])
    if not data.startswith(b'\xff\xd8'):
        return None
    fh = io.BytesIO(data)
    fh.seek(2)
    while fh.read(1) == b'\xff':
        marker = fh.read(1)
        while marker == b'\xff':
            marker = fh.read(1)
        if not marker or marker in (b'\xd9', b'\xda'):
            return None
        size = int.from_bytes(fh.read(2), 'big')
        if size < 2:
            return None
        if marker[0] in (192,193,194,195,197,198,199,201,202,203,205,206,207):
            meta = fh.read(5)
            if len(meta) == 5:
                h, w = struct.unpack('>HH', meta[1:])
                return w, h
            return None
        fh.seek(size - 2, 1)
    return None


def relationships(archive, part):
    folder, name = posixpath.split(part)
    relpath = posixpath.join(folder, '_rels', name + '.rels')
    try:
        doc = ET.fromstring(archive.read(relpath))
    except KeyError:
        return {}
    result = {}
    for rel in doc:
        mode = rel.get('TargetMode', 'Internal')
        value = rel.get('Target', '')
        if mode != 'External':
            value = posixpath.normpath(posixpath.join(folder, unquote(value))).lstrip('/')
        result[rel.attrib['Id']] = (mode, value)
    return result


def pictures(node, sx=1., sy=1.):
    for shape in node:
        if shape.tag == '{' + NS['p'] + '}pic':
            yield shape, sx, sy
        elif shape.tag == '{' + NS['p'] + '}grpSp':
            outer = shape.find('p:grpSpPr/a:xfrm/a:ext', NS)
            inner = shape.find('p:grpSpPr/a:xfrm/a:chExt', NS)
            x, y = sx, sy
            if outer is not None and inner is not None:
                for a in ('cx', 'cy'):
                    if int(inner.attrib[a]) <= 0:
                        raise ValueError('Invalid PPTX group scale')
                x *= int(outer.attrib['cx']) / int(inner.attrib['cx'])
                y *= int(outer.attrib['cy']) / int(inner.attrib['cy'])
            yield from pictures(shape, x, y)


def analyze(path, drawing_pages, viewport_width=1920):
    if not 320 <= viewport_width <= 16384:
        raise ValueError('Viewport width must be 320–16384 pixels')
    findings, images, sizes = [], [], {}
    def add(page, picture, kind, reason):
        findings.append({'page':page, 'object':picture, 'level':kind, 'code':reason})
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        if sum(m.file_size for m in members) > LIMIT:
            raise ValueError('PPTX uncompressed size exceeds 512 MiB')
        names = set(archive.namelist())
        if len(members) != len(names):
            raise ValueError('Duplicate ZIP member')
        presentation = 'ppt/presentation.xml'
        doc = ET.fromstring(archive.read(presentation))
        sw = int(doc.find('p:sldSz', NS).attrib['cx'])
        if sw <= 0:
            raise ValueError('Invalid slide width')
        order = doc.findall('p:sldIdLst/p:sldId', NS)
        if not order or any(n > len(order) for n in drawing_pages):
            raise ValueError('Empty presentation or drawing page outside presentation')
        slide_rels = relationships(archive, presentation)
        for page, row in enumerate(order, 1):
            mode, part = slide_rels[row.attrib[RID+'id']]
            if mode == 'External':
                raise ValueError('External slide cannot be inspected')
            slide = ET.fromstring(archive.read(part))
            rels = relationships(archive, part)
            for key,(mode,target) in rels.items():
                if mode=='External' and not target.startswith(('http://','https://','mailto:')):
                    add(page,key,'review','external_local_dependency_check_recipient_playback')
            tree = slide.find('p:cSld/p:spTree', NS)
            if tree is None:
                raise ValueError(f'Missing slide shape tree on page {page}')
            for picture, sx, sy in pictures(tree):
                prop = picture.find('p:nvPicPr/p:cNvPr', NS)
                name = prop.get('name','picture') if prop is not None else 'picture'
                fill = picture.find('p:blipFill', NS)
                blip = picture.find('p:blipFill/a:blip', NS)
                if blip is None:
                    add(page,name,'review','picture_without_blip')
                    continue
                if blip.get(RID+'link'):
                    add(page,name,'review','linked_picture')
                key = blip.get(RID+'embed')
                if key not in rels or rels[key][0]=='External' or rels[key][1] not in names:
                    add(page,name,'error','picture_without_available_embedded_asset')
                    continue
                media = rels[key][1]
                if media not in sizes:
                    with archive.open(media) as f:
                        sizes[media] = raster_size(f.read(1024*1024))
                size = sizes[media]
                crop = fill.find('a:srcRect',NS)
                fractions = [float(crop.get(k,'0'))/100000 if crop is not None else 0 for k in ('l','r','t','b')]
                ext = picture.find('p:spPr/a:xfrm/a:ext', NS)
                info = dict(page=page, name=name, part=media, native_pixels=size, crop=fractions)
                images.append(info)
                if page in drawing_pages and any(f > .005 for f in fractions):
                    add(page,name,'review','drawing_cropped_check_scale_and_labels')
                if size is None or ext is None or not all(size):
                    add(page,name,'review','vector_or_unmeasured_image_review_at_delivery_size')
                    continue
                if fill.find('a:tile', NS) is not None:
                    add(page,name,'review','tiled_background_has_no_single_display_size')
                    continue
                px = [int(ext.attrib['cx'])*sx*viewport_width/sw, int(ext.attrib['cy'])*sy*viewport_width/sw]
                avail = [size[0]*(1-fractions[0]-fractions[1]),size[1]*(1-fractions[2]-fractions[3])]
                if not all(math.isfinite(x) and x > 0 for x in px+avail):
                    add(page,name,'error','invalid_picture_geometry')
                    continue
                ratios = [a/b for a,b in zip(avail,px)]
                ratio = min(ratios)
                info.update(display_pixels=[round(x) for x in px],source_pixels_per_display_pixel=round(ratio,3))
                if ratio < 1 and page in drawing_pages:
                    add(page,name,'review','drawing_upscaled_at_target_width')
                if abs(ratios[0]/ratios[1] - 1) > .035 and page in drawing_pages:
                    add(page,name,'review','drawing_aspect_ratio_changed')
    return dict(schema='archjia-ppt-figures/1', slide_count=len(order), viewport_width=viewport_width,
                drawing_pages=sorted(drawing_pages), pictures=images, findings=findings,
                status='error' if any(f['level']=='error' for f in findings) else 'review' if findings else 'pass',
                native_playback_checked=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pptx',type=Path)
    parser.add_argument('--drawing-slides',default='',help='1-based slide numbers, e.g. 4,6-9')
    parser.add_argument('--viewport-width',type=int,default=1920)
    parser.add_argument('--strict',action='store_true',help='Return 1 for a visual review item as well as errors')
    args=parser.parse_args()
    try:
        result=analyze(args.pptx,page_set(args.drawing_slides),args.viewport_width)
    except (OSError,zipfile.BadZipFile,ET.ParseError,KeyError,ValueError,struct.error,RuntimeError) as exc:
        result=dict(status='error',message=str(exc))
    print(json.dumps(result,ensure_ascii=True,indent=2))
    return int(result['status']=='error' or (args.strict and result['status']=='review'))

if __name__=='__main__':
    sys.exit(main())
