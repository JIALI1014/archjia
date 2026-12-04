'use strict';
// ArchJIA's layout adapter. PptxGenJS remains a separately licensed dependency.
const fs = require('node:fs');
const path = require('node:path');
const PptxGenJS = require('pptxgenjs');
const backendPackage = JSON.parse(fs.readFileSync(path.join(__dirname, 'node_modules/pptxgenjs/package.json'), 'utf8'));
if (process.argv[2] === '--preflight') {
  console.log(JSON.stringify({ok: backendPackage.version === '4.0.1', version: backendPackage.version, node:process.versions.node, transport:'local-file', network_requests:0}));
  process.exit(backendPackage.version === '4.0.1' ? 0 : 1);
}
const W = 13.333333, H = 7.5;
const schemes = {
  'black-gold': {bg:'0A0A09',fg:'F4F1EA',accent:'C3AB79',muted:'A8A49A',rule:'3A352B',image:'151512'},
  'white-paper':{bg:'FAF9F5',fg:'20211E',accent:'80663A',muted:'64685F',rule:'D9D8D0',image:'F0EFE9'}
};

async function run() {
  const input=JSON.parse(fs.readFileSync(process.argv[2],'utf8').replace(/^\uFEFF/,''));
  const {spec,assets}=input;
  const output=path.resolve(input.output);
  if(fs.existsSync(output))throw new Error('Refusing to overwrite a PPTX');
  const t=schemes[spec.theme];
  if(!t)throw new Error('Unknown theme');
  const pptx=new PptxGenJS();
  pptx.defineLayout({name:'ARCHJIA_WIDE',width:W,height:H});pptx.layout='ARCHJIA_WIDE';
  pptx.author=spec.author;pptx.subject='Architectural scheme presentation';pptx.title=spec.project;pptx.company='ArchJIA';pptx.lang=spec.language;
  pptx.theme={headFontFace:'Microsoft YaHei',bodyFontFace:'Microsoft YaHei',lang:spec.language};
  const shape=pptx.ShapeType;
  let figures=0;
  function safeBox(x,y,w,h) { if([x,y,w,h].some(v=>!Number.isFinite(v))||Math.min(x,y,w,h)<0||x+w>W+.001||y+h>H+.001)throw new Error('Layout rectangle outside slide'); }
  function text(slide,value,x,y,w,h,fontSize=22,opts={}) {
    if(!value)return;
    safeBox(x,y,w,h);
    // Conservative fit estimate refuses dense inputs instead of silently shrinking.
    const capacity=w*72/fontSize*.93;
    let lines=0;
    for(const part of value.split('\n')) {
      let units=0;for(const c of part)units+=/[\u2e80-\uffff]/u.test(c)?1:0.56;
      lines+=Math.max(1,Math.ceil(units/capacity));
    }
    if(lines*fontSize/72*1.3>h+.08)throw new Error('Text exceeds layout capacity; shorten or split slide: '+value.slice(0,40));
    slide.addText(value,{x,y,w,h,fontSize,fontFace:'Microsoft YaHei',color:t.fg,margin:0,breakLine:false,valign:'top',paraSpaceAfterPt:6,...opts});
  }
  function body(slide,values,x,y,w,h,font=22) {
    text(slide,(values||[]).join('\n\n'),x,y,w,h,font,{paraSpaceAfterPt:8});
  }
  function frame(slide,s,index) {
    slide.background={color:t.bg};
    text(slide,s.stage||'ARCHJIA / DESIGN PRESENTATION',.65,.26,11.9,.3,11,{color:t.accent,charSpacing:1.5});
    slide.addShape(shape.line,{x:.65,y:7.0,w:12.0,h:0,line:{color:t.rule,width:.6}});
    text(slide,spec.project,.65,7.13,10.9,.22,10,{color:t.muted});
    text(slide,String(index+1).padStart(2,'0'),12.05,7.1,.6,.25,12,{color:t.accent,align:'right'});
  }
  function title(slide,s) {
    text(slide,s.title,.65,.78,12,.85,32,{bold:true});
    if(s.subtitle)text(slide,s.subtitle,.67,1.59,12,.55,17,{color:t.muted});
  }
  function image(slide,aid,box,label) {
    const a=assets[aid]; if(!a)throw new Error('Missing image id');
    const {x,y,w,h}=box;safeBox(x,y,w,h);
    const aspect=a.image.width/a.image.height;
    let iw=w,ih=w/aspect;if(ih>h){ih=h;iw=h*aspect;}
    const ix=x+(w-iw)/2,iy=y+(h-ih)/2;
    slide.addImage({path:a.render_path,x:ix,y:iy,w:iw,h:ih,altText:a.caption});figures++;
    if(label)text(slide,label,x,y+h+.08,w,.3,15,{color:t.accent});
    const points=a.callouts||[];
    for(let i=0;i<points.length;i++) {
      const p=points[i],px=ix+p.x*iw,py=iy+p.y*ih;
      const tx=Math.max(x,Math.min(x+w-2.3,px+.12)),ty=Math.max(y,Math.min(y+h-.42,py-.2));
      slide.addShape(shape.ellipse,{x:Math.max(x,Math.min(x+w-.10,px-.05)),y:Math.max(y,Math.min(y+h-.10,py-.05)),w:.10,h:.10,line:{color:t.accent,width:1},fill:{color:t.accent}});
      text(slide,p.label,tx,ty,2.3,.42,12,{color:t.accent,bold:true,fill:{color:t.bg,transparency:12},margin:2});
    }
  }
  for(let index=0;index<spec.slides.length;index++) {
    const s=spec.slides[index],slide=pptx.addSlide();frame(slide,s,index);
    const hasSubtitle=Boolean(s.subtitle),top=hasSubtitle?2.25:1.92;
    const refs=s.assets||[],labels=s.labels||[];
    if(s.layout==='cover') {
      text(slide,s.title,.75,1.5,6.0,2.2,42,{bold:true});
      if(s.subtitle)text(slide,s.subtitle,.78,4.05,5.8,1.0,20,{color:t.accent});
      text(slide,spec.author,.8,6.12,5.8,.4,16,{color:t.muted});
      if(refs[0])image(slide,refs[0],{x:7.05,y:1.15,w:5.65,h:5.6});
    } else if(s.layout==='statement'||s.layout==='closing') {
      title(slide,s);
      if(refs[0]) {
        body(slide,s.body,.72,top+.20,6.85,6.6-top-.3,24);
        image(slide,refs[0],{x:8.0,y:top+.20,w:4.65,h:6.5-top-.3});
      } else body(slide,s.body,.72,top+.20,11.7,6.6-top-.3,24);
    } else if(s.layout==='hero') {
      title(slide,s);
      if(refs[0])image(slide,refs[0],{x:.65,y:top,w:8.0,h:6.55-top},labels[0]);
      body(slide,s.body,9.0,top+.16,3.6,6.6-top-.3,20);
    } else if(s.layout==='compare') {
      title(slide,s);
      const h=s.body?.length?3.8:6.35-top;
      refs.forEach((aid,i)=>image(slide,aid,{x:.65+i*6.15,y:top,w:5.85,h},labels[i]||assets[aid].caption));
      if(s.body?.length)body(slide,s.body,.7,top+h+.58,11.9,.95,18);
    } else if(s.layout==='process'||s.layout==='drawings') {
      title(slide,s);const n=refs.length||1,gap=.28,w=(12.0-(n-1)*gap)/n;
      refs.forEach((aid,i)=>image(slide,aid,{x:.65+i*(w+gap),y:top+.15,w,h:3.5},labels[i]||assets[aid].caption));
      body(slide,s.body,.7,top+4.15,11.85,Math.max(.35,6.8-top-4.15),18);
    } else if(s.layout==='metrics') {
      title(slide,s);
      const colWidth=11.95/s.table[0].length, rowHeights=s.table.map(row=>{
        const lines=Math.max(...row.map(value=>{
          let units=0;for(const c of value)units+=/[\u2e80-\uffff]/u.test(c)?1:.56;
          return Math.max(1,Math.ceil(units/((colWidth-.22)*72/18*.93)));
        }));
        return Math.max(.54,lines*18/72*1.3+.18);
      });
      const tableY=top+.15,tableHeight=rowHeights.reduce((a,b)=>a+b,0),bottomLimit=6.68;
      if(tableY+tableHeight>bottomLimit)throw new Error('Table exceeds slide capacity; shorten cells or split metrics slide');
      const rows=s.table.map((row,i)=>row.map(value=>({text:value,options:{bold:i===0,color:i===0?t.accent:t.fg,fill:t.bg,fontFace:'Microsoft YaHei',fontSize:18}})));
      slide.addTable(rows,{x:.67,y:tableY,w:11.95,colW:Array(s.table[0].length).fill(colWidth),border:{type:'solid',color:t.rule,pt:.6},margin:.1,fontSize:18,rowH:rowHeights,autoPage:false,breakLine:false,color:t.fg,fill:t.bg,verbose:false});
      if(s.body?.length) {
        const bodyY=tableY+tableHeight+.28;
        if(bottomLimit-bodyY<.30)throw new Error('Table and body exceed slide capacity; split metrics slide');
        body(slide,s.body,.72,bodyY,11.85,bottomLimit-bodyY,17);
      }
    } else throw new Error('Unsupported layout');
    const sourceLines=refs.map(aid=>'Source: '+assets[aid].source+'\nKind: '+assets[aid].kind+'\nCaption: '+assets[aid].caption+(assets[aid].scale_note?'\nScale evidence: '+assets[aid].scale_note:''));
    slide.addNotes([s.notes||'No additional speaker notes supplied.',...sourceLines].join('\n\n'));
  }
  await pptx.writeFile({fileName:output,compression:true});
  console.log(JSON.stringify({ok:true,backend:'PptxGenJS',version:backendPackage.version,slide_count:spec.slides.length,image_placements:figures,theme:spec.theme,editable_text:true,pptx_rendered:false,network_requests:0}));
}
run().catch(error=>{console.error(error.message);process.exit(1);});
