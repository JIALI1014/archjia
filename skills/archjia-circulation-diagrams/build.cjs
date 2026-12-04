'use strict';
const fs = require('node:fs');
const path = require('node:path');
const PptxGenJS = require('../../providers/presentation/node_modules/pptxgenjs');

function text(value, limit) {
  if (typeof value !== 'string' || !value.trim() || [...value].length > limit || /[\x00-\x1f]/.test(value)) throw Error('Invalid or oversized text');
  return value.trim();
}

async function build(input, output) {
  if (!input || !output) throw Error('Usage: build.cjs INPUT.json NEW_DIRECTORY');
  if (fs.statSync(input).size > 65536) throw Error('Input exceeds 64 KiB');
  const spec = JSON.parse(fs.readFileSync(input, 'utf8').replace(/^\uFEFF/, ''));
  const title = text(spec.title, 34), source = text(spec.source, 70);
  if (!Array.isArray(spec.columns) || spec.columns.length < 2 || spec.columns.length > 5) throw Error('Use two to five columns');
  const nodes = new Map(), edges = [], seen = new Set();
  for (const [column, list] of spec.columns.entries()) {
    if (!Array.isArray(list) || !list.length || list.length > 4) throw Error('Use one to four spaces per column');
    list.forEach((item, row) => {
      if (typeof item.id !== 'string' || !/^[a-z][a-z0-9_]{0,31}$/.test(item.id) || nodes.has(item.id) || item.id === 'end') throw Error('Invalid or duplicate node ID');
      nodes.set(item.id,{id:item.id, name:text(item.text,12), column, x:.7+column*9.78/(spec.columns.length-1), y:1.8+(row+(4-list.length)/2)*1.05});
    });
  }
  if (!Array.isArray(spec.edges) || !spec.edges.length || spec.edges.length>64) throw Error('Specify connections');
  for (const edge of spec.edges) {
    if (!Array.isArray(edge) || edge.length!==2) throw Error('Use node ID pairs');
    const [a,b]=edge.map(id=>nodes.get(id)), key=JSON.stringify(edge);
    if (!a || !b || b.column!==a.column+1 || seen.has(key)) throw Error('Use unique connections to the next column');
    seen.add(key); edges.push([a,b]);
  }
  const deck = new PptxGenJS(); deck.layout='LAYOUT_WIDE'; deck.author='ArchJIA';
  const slide = deck.addSlide(); slide.background={color:'F8F7F2'};
  const font={fontFace:'Microsoft YaHei',margin:0,breakLine:false,color:'253531'};
  slide.addText(title,{...font,x:.7,y:.55,w:11.9,h:.68,fontSize:32,bold:true});
  for (const [a,b] of edges) {
    const y1=a.y+.32,y2=b.y+.32;
    slide.addShape(deck.ShapeType.line,{x:a.x+2.05,y:Math.min(y1,y2),w:b.x-a.x-2.05,h:Math.abs(y2-y1),
      flipV:y2<y1,line:{color:'657E76',width:1.8,endArrowType:'triangle'}});
  }
  for (const n of nodes.values()) slide.addText(n.name,{...font,x:n.x,y:n.y,w:2.05,h:.64,fontSize:14,
    align:'center',valign:'mid',fill:{color:'E5EBE6'},line:{color:'93A69D',width:1},objectName:n.id});
  slide.addText(source,{...font,x:.7,y:6.78,w:11.9,h:.36,fontSize:12,color:'52625D'});
  const escapeLabel=s=>Array.from(s).map(c=>/^[\p{L}\p{N} ]$/u.test(c)?c:'#'+c.codePointAt(0)+';').join('');
  const mmd=['flowchart LR',...Array.from(nodes.values(),n=>'  '+n.id+'["'+escapeLabel(n.name)+'"]'),...edges.map(([a,b])=>'  '+a.id+' --> '+b.id)].join('\n')+'\n';
  const bytes=await deck.write({outputType:'nodebuffer'});
  fs.mkdirSync(path.dirname(path.resolve(output)),{recursive:true});
  fs.mkdirSync(output); // exclusive new directory; preserve an existing job
  fs.writeFileSync(path.join(output,'diagram.pptx'),bytes,{flag:'wx'});
  fs.writeFileSync(path.join(output,'diagram.mmd'),mmd,{flag:'wx'});
  console.log(JSON.stringify({nodes:nodes.size,connections:edges.length,output:path.resolve(output)}));
}
build(...process.argv.slice(2)).catch(err=>{console.error(err.message);process.exitCode=1;});
