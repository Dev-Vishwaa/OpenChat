'use strict';
const OfficeArt=(()=>{
 const drawing='http://schemas.openxmlformats.org/drawingml/2006/';
 function add(z,folder,pictures){
  for(const [i,data] of Object.entries(pictures))z.file(folder+'/media/plate'+i+'.jpg',data,{base64:true})
 }
 function types(xml){
  return /Extension=["']jpg["']/i.test(xml)?xml:xml.replace('</Types>','<Default Extension="jpg" ContentType="image/jpeg"/></Types>')
 }
 function rel(xml,i,slide=false){
  return xml.replace('</Relationships>','<Relationship Id="plate'+i+'" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="'+(slide?'../':'')+'media/plate'+i+'.jpg"/></Relationships>')
 }
 async function word(z,pictures){
  if(!Object.keys(pictures).length)return;
  add(z,'word',pictures);
  const file='word/_rels/document.xml.rels',ct='[Content_Types].xml';
  let xml=await z.file(file).async('string');
  for(const i of Object.keys(pictures))xml=rel(xml,i);
  z.file(file,xml);z.file(ct,types(await z.file(ct).async('string')))
 }
 function figure(i){
  const n=i+1,size=i?2489200:3124200;
  return `<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:drawing><wp:inline xmlns:wp="${drawing}wordprocessingDrawing" xmlns:a="${drawing}main" xmlns:pic="${drawing}picture" distT="0" distB="0" distL="0" distR="0">
   <wp:extent cx="${size}" cy="${size}"/><wp:docPr id="${n}" name="Illustration ${n}"/><a:graphic><a:graphicData uri="${drawing}picture">
   <pic:pic><pic:nvPicPr><pic:cNvPr id="${n}" name="plate${i}.jpg"/><pic:cNvPicPr/></pic:nvPicPr>
   <pic:blipFill><a:blip r:embed="plate${i}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
   <pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="${size}" cy="${size}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>
   </pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>`
 }
 function slide(i){
  const extent=(i?266:318)*12700;
  return `<p:pic><p:nvPicPr><p:cNvPr id="990" name="Illustration"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="plate${i}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="${(i?628:575)*12700}" y="${(i?204:116)*12700}"/><a:ext cx="${extent}" cy="${extent}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>`
 }
 return {word,figure,slide,add,types,rel}
})();
