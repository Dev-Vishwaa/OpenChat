'use strict';
// The table of contents is filled only once all chapter destinations are known.
function printVolume(d,theme,pictures){
 const pdf=new jspdf.jsPDF({unit:'pt',format:'a4',compress:true});
 const t=d.story&&theme.id==='atelier'?{ink:'173340',paper:'FFFCF5',accent:'994D24',highlight:'E4B76E'}:theme;
 const serif=d.story||['editorial','atelier','academic'].includes(theme.id);
 const clean=s=>String(s||'').replace(/[“”]/g,'"').replace(/[’‘]/g,"'").replace(/[\u2010-\u2014]/g,'-').replace(/•/g,'-').replace(/\*\*(.*?)\*\*/g,'$1');
 const center=297.64,W=595.28,H=841.89,margin=64,width=W-2*margin;
 const style=(size,col=t.ink,face='normal',type=serif?'times':'helvetica')=>{
  pdf.setFont(type,face);pdf.setFontSize(size);pdf.setTextColor('#'+col)
 };
 const line=(x,y,w,col=t.highlight,stroke=.55)=>{pdf.setLineWidth(stroke);pdf.setDrawColor('#'+col);pdf.line(x,y,x+w,y)};
 const frame=(x,y,w,h,col,stroke=.6)=>{pdf.setDrawColor('#'+col);pdf.setLineWidth(stroke);pdf.rect(x,y,w,h)};
 const middle=(s,y)=>pdf.text(clean(s),center,y,{align:'center'});
 const fit=(s,max)=>{let text=clean(s);while(text.length&&pdf.getTextWidth(text)>max)text=text.slice(0,-1);return text};
 function plate(index,y,size){
  const x=center-size/2;
  frame(x-5,y-5,size+10,size+10,t.highlight,1);
  pdf.addImage('data:image/jpeg;base64,'+pictures[index],'JPEG',x,y,size,size,'art'+index,'FAST')
 }
 const base=color=>{pdf.setFillColor('#'+color);pdf.rect(0,0,W,H,'F')};
 const folio=()=>pdf.getNumberOfPages();
 let y;
 function page(){
  pdf.addPage();base(t.paper);
  style(9,t.accent,'italic');middle(fit(d.title,width),37);line(margin,50,width);
  line(margin,785,width);style(10,t.ink);middle(String(folio()),808);y=82
 }
 base(t.ink);frame(30,30,W-60,H-60,t.highlight,1);frame(37,37,W-74,H-74,t.highlight,.4);
 style(10,t.highlight,'bold','helvetica');middle(d.sections.length+' '+(d.story?'CHAPTERS':'SECTIONS'),100);
 let size=38,lines;
 do{style(size,t.paper,'bold');lines=pdf.splitTextToSize(clean(d.title),435);if(lines.length*size<=163)break;size-=2}while(size>=20);
 let baseline=135+Math.max(0,145-lines.length*size*1.1)/2+size;
 for(const s of lines){middle(s,baseline);baseline+=size*1.1}
 if(d.subtitle){
  style(14,t.paper,'italic');
  const subtitle=pdf.splitTextToSize(clean(d.subtitle),420);
  subtitle.slice(0,3).forEach((s,k)=>middle(s,332+k*18))
 }
 if(pictures[0])plate(0,401,295);
 else{
  pdf.setDrawColor('#'+t.highlight);pdf.setLineWidth(.7);
  for(let i=0;i<24;i++){
   const a=i*Math.PI/12;
   pdf.circle(center+54*Math.cos(a),538+54*Math.sin(a),62,'S')
  }
  pdf.circle(center,538,127,'S');pdf.circle(center,538,132,'S')
 }
 line(center-45,741,90,t.highlight,1);
 const toc=[],destinations=[];
 for(let i=0;i<d.sections.length;i+=12){page();toc.push(folio())}
 page();
 d.sections.forEach((s,i)=>{
  const chapter=String(i+1).padStart(2,'0'),pic=pictures[i+1];
  const titleSize=serif?23:21;
  style(titleSize,t.ink,'bold');
  const heading=pdf.splitTextToSize(clean(s.heading),width-20);
  if(y>82&&y+heading.length*28+(pic?341:154)>765)page();
  else if(y>82)y+=27;
  destinations.push({pageNumber:folio(),top:y-25});
  style(9,t.accent,'bold','helvetica');
  line(center-109,y-3,42);line(center+67,y-3,42);
  middle((d.story?'CHAPTER  ':'SECTION  ')+chapter,y);y+=30;
  style(titleSize,t.ink,'bold');heading.forEach(h=>{middle(h,y);y+=28});
  if(pic){
   plate(i+1,y+4,208);y+=243
  }else y+=6;
  const paragraphs=clean(s.body).split(/\n+/).map(s=>s.trim()).filter(Boolean);
  const bodySize=serif?12.5:11.5,leading=serif?17.8:17;
  for(const para of paragraphs){
   style(bodySize);const lines=pdf.splitTextToSize(para,width);
   for(let j=0;j<lines.length;){
    let room=Math.floor((765-y)/leading)+1,rest=lines.length-j;
    if(room<1||room===1&&rest>1){page();style(bodySize);continue}
    if(rest===room+1&&room>2)room--;
    const count=Math.min(rest,room);
    for(let k=0;k<count;k++){
     pdf.text(lines[j++],margin,y);y+=leading
    }
    if(j<lines.length){page();style(bodySize)}
   }
   y+=6
  }
 });
 if(d.story&&y<=746){style(9,t.accent,'bold','helvetica');middle('F I N I S',y+16)}
 toc.forEach((num,k)=>{
  pdf.setPage(num);style(27,t.ink,'bold');middle(k?'Contents, continued':'Contents',114);
  line(margin,143,width,t.accent,1);
  d.sections.slice(k*12,k*12+12).forEach((s,j)=>{
   const i=k*12+j,y=180+j*49,dest=destinations[i];
   style(10,t.accent,'bold','helvetica');pdf.text(String(i+1).padStart(2,'0'),margin+4,y);
   pdf.text(String(dest.pageNumber),W-margin-4,y,{align:'right'});
   style(13,t.ink,'bold');let text=pdf.splitTextToSize(clean(s.heading),width-82);
   if(text.length>2){style(10,t.ink,'bold');text=pdf.splitTextToSize(clean(s.heading),width-82)}
   pdf.text(text,margin+40,y-(text.length-1)*6);
   line(margin,y+23,width);pdf.link(margin,y-20,width,42,dest)
  })
 });
 pdf.setProperties({title:clean(d.title),author:'OpenChat'});
 return new Uint8Array(pdf.output('arraybuffer'))
}

async function verifyPDF(data,d,pictures){
 const pdf=await pdfOpen(data);
 try{
  const pages=pdf.numPages;
  if(!pages)throw Error('No PDF pages were created.');
  let rendered='',imageCount=0;
  for(let i=1;i<=pages;i++){
   if(task)checkStop();
   const pg=await pdf.getPage(i);
   try{
    const text=(await pg.getTextContent()).items.map(v=>v.str).join(' ');
    if(!text.trim())throw Error('PDF contains a blank page.');
    rendered+=' '+text;
    if(Object.keys(pictures).length){
     const list=await pg.getOperatorList();
     imageCount+=list.fnArray.filter(n=>n===85||n===82).length
    }
    if(task)ActivityLog.progress(task,'Page '+i+' of '+pages)
   }finally{pg.cleanup()}
  }
  const compact=v=>String(v).toLowerCase().replace(/[^\p{L}\p{N}]/gu,'');
  const all=compact(rendered);
  if(!all.includes(compact(d.title))||d.sections.some(s=>!all.includes(compact(s.heading))||
    !all.includes(compact(s.body.slice(-70)))))throw Error('Could not verify all PDF sections.');
  if(imageCount<Object.keys(pictures).length)throw Error('An illustration was missing from the PDF.');
  return pages
 }finally{await pdf.destroy()}
}
