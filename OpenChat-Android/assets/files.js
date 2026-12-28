'use strict';
const mimeTypes={pdf:'application/pdf',pptx:'application/vnd.openxmlformats-officedocument.presentationml.presentation',docx:'application/vnd.openxmlformats-officedocument.wordprocessingml.document',xlsx:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',csv:'text/csv',md:'text/markdown',html:'text/html',py:'text/x-python',js:'text/javascript',txt:'text/plain',jpg:'image/jpeg',jpeg:'image/jpeg',png:'image/png',webp:'image/webp',gif:'image/gif'};
const ext=f=>f.name.toLowerCase().split('.').pop();
const mime=f=>mimeTypes[ext(f)]||'application/octet-stream';
const isImage=f=>mime(f).startsWith('image/');
const bytes=f=>call('readFile',{id:f.id});
const binary=data=>Uint8Array.from(atob(data),x=>x.charCodeAt(0));
const decode=data=>new TextDecoder().decode(binary(data));
function encode(data){let result='';for(let i=0;i<data.length;i+=16384)result+=String.fromCharCode(...data.subarray(i,i+16384));return btoa(result)}
const saveText=(name,text)=>call('saveFile',{name,data:encode(new TextEncoder().encode(text))});
const download=async f=>{await call('download',{id:f.id,name:f.name,mime:mime(f)});notify('Saved to Files')};
const xml=v=>esc(v).replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g,'');
for(let [name,ink,accent,paper,highlight,cues] of [
 ['executive','10243C','125A9C','F4F8FC','62C9E7','company|strategy|corporate|executive'],
 ['ledger','0D352E','057258','F2F8F4','7BDDB3','financial|budget|revenue|money|sales'],
 ['editorial','2C2027','A93931','FFF8F0','F4B883','writing|literature|essay|culture'],
 ['midnight','171D41','535CCA','F4F5FF','A7B9FF','technology|design|digital'],
 ['minimal','212324','505A66','F7F8FA','B1CBDC','minimal|simple'],
 ['harvest','52280F','95411B','FFF8E8','FFCB64','cook|food|farm|recipe'],
 ['voyage','113F58','0C6F7A','EFF9FA','57E8D8','tourism|travel|trip|holiday'],
 ['studio','482065','8430AB','FBF5FF','E9A8FF','art|fashion|creative'],
 ['academic','1B3148','354F70','F7F7F4','90B9C8','research|study|science|patent'],
 ['workshop','3E2325','95401D','FFF6F5','F4A190','lesson|class|training|workshop']
])THEMES[name]={ink,accent,paper,highlight,cues,heading:name==='editorial'?'Georgia':'Calibri',body:'Calibri'};
function design(text){
 let id=state.theme==='Auto'?Object.keys(THEMES).find(k=>new RegExp(THEMES[k].cues,'i').test(text.slice(0,600)))||'executive':state.theme;
 return {id,...THEMES[id]}
}
const schema={
 pdf:'{"title":"...","subtitle":"...","sections":[{"heading":"...","body":"2-4 specific paragraphs, with line breaks between paragraphs"}]}',
 pptx:'{"title":"...","subtitle":"...","sections":[{"heading":"slide title up to 60 characters","body":"2-4 concise points separated by newline characters, at most 300 characters per slide"}]}',
 xlsx:'{"title":"...","columns":["column names"],"rows":[["values",123]]}'
};
schema.docx=schema.pdf;schema.csv=schema.xlsx;
function validate(d,format){
 if(typeof d?.title!=='string'||!d.title.trim()||d.title.length>130)throw Error('Use a short descriptive title.');
 if(/\blorem ipsum\b|\[insert .*?\]|\bplaceholder text\b/i.test(JSON.stringify(d)))throw Error('Replace unfinished placeholder content.');
 if(['xlsx','csv'].includes(format)){
 if(!Array.isArray(d.columns)||!d.columns.length||d.columns.length>64||!Array.isArray(d.rows)||!d.rows.length||d.rows.length>5000||d.rows.some(row=>!Array.isArray(row)||row.length!==d.columns.length||row.some(v=>typeof v==='object'&&v!==null)))throw Error('Supply data rows matching the column count.');
 }else{
 if(!Array.isArray(d.sections)||!d.sections.length||d.sections.length>60)throw Error('Provide 1 to 60 complete sections.');
 for(let s of d.sections){
 if(Array.isArray(s.body))s.body=s.body.join('\n');
 if(typeof s.heading!=='string'||!s.heading.trim()||typeof s.body!=='string'||s.body.trim().length<10)throw Error('Write a meaningful heading and supporting details for each section.');
 if(format==='pptx'&&(s.heading.length>90||s.body.length>390||s.body.split('\n').length>7))throw Error('Shorten each slide to 4 lines and 300 characters.')
 }
 }
 return d
}
function pdfFile(d,t){
 const pdf=new jspdf.jsPDF({unit:'pt',format:'a4',compress:true});
 let y=0,page=0;
 const clean=v=>String(v).replace(/[“”]/g,'"').replace(/[’‘]/g,"'").replace(/[\u2010-\u2014]/g,'-').replace(/•/g,'-');
 function rect(x,y,w,h,c){pdf.setFillColor('#'+c);pdf.rect(x,y,w,h,'F')}
 function font(size,bold,color){pdf.setFont('helvetica',bold?'bold':'normal');pdf.setFontSize(size);pdf.setTextColor('#'+color)}
 function start(){
 if(page++)pdf.addPage();rect(0,0,596,842,t.paper);
 rect(46,36,22,4,t.accent);font(9,true,t.accent);pdf.text(clean(d.title).slice(0,65),76,41);
 rect(46,790,502,.6,t.highlight);font(9,false,t.ink);pdf.text(today(),46,812);pdf.text(String(page).padStart(2,'0'),535,812);y=84
 }
 function write(v,size,bold,col,height){
 font(size,bold,col);let lines=pdf.splitTextToSize(clean(v),490);
 for(let line of lines){if(y>768){start();font(size,bold,col)}pdf.text(line,48,y);y+=height}
 }
 start();write(d.title,29,true,t.ink,34);if(d.subtitle){y+=4;write(d.subtitle,13,false,t.accent,18)}y+=8;
 d.sections.forEach((s,i)=>{
 let bodyLines=(text,size,bold)=>{font(size,bold,t.ink);return pdf.splitTextToSize(clean(text),490).length};
 const needed=55+bodyLines('00    '+s.heading,16,true)*22+bodyLines(s.body,11.5,false)*17;
 if(y>675||(y+needed>775&&needed<678))start();y+=10;rect(48,y,26,3,t.accent);y+=25;
 write(String(i+1).padStart(2,'0')+'    '+s.heading,16,true,t.ink,22);y+=4;
 write(s.body,11.5,false,t.ink,17);y+=12
 });
 pdf.setProperties({title:d.title,author:'OpenChat'});
 return new Uint8Array(pdf.output('arraybuffer'))
}
async function base(format){return JSZip.loadAsync(await (await fetch(format+'.zip')).arrayBuffer())}
async function wordFile(d,t,pictures={}){
 let z=await base('docx'),path='word/document.xml',doc=await z.file(path).async('string');
 const p=(text,size,color,bold=false,space=100,style='')=>`<w:p><w:pPr>${style?'<w:pStyle w:val="'+style+'"/>':''}${bold?'<w:keepNext/>':''}<w:spacing w:before="${space}" w:after="115" w:line="310" w:lineRule="auto"/></w:pPr><w:r><w:rPr><w:rFonts w:ascii="${xml(bold?t.heading:t.body)}" w:hAnsi="${xml(bold?t.heading:t.body)}"/>${bold?'<w:b/>':''}<w:color w:val="${color}"/><w:sz w:val="${size}"/></w:rPr><w:t xml:space="preserve">${xml(text)}</w:t></w:r></w:p>`;
 await OfficeArt.word(z,pictures);
 const plate=i=>pictures[i]?OfficeArt.figure(i):'';
 let body=p(d.title,56,t.ink,true,100,'Title')+p(d.subtitle||today(),26,t.accent)+plate(0);
 d.sections.forEach((s,i)=>body+=p(String(i+1).padStart(2,'0')+'   '+s.heading,32,t.accent,true,300,'Heading1')+plate(i+1)+s.body.split('\n').filter(Boolean).map(v=>p(v,23,t.ink)).join(''));
 z.file(path,doc.replace('<w:body>',()=>'<w:body>'+body));return z
}
async function slidesFile(d,t,pictures={}){
 let z=await base('pptx'),path='ppt/presentation.xml',links='ppt/_rels/presentation.xml.rels',types='[Content_Types].xml';
 let [deck,rels,ct,template,layout]=await Promise.all([path,links,types,'ppt/slides/slide1.xml','ppt/slides/_rels/slide1.xml.rels'].map(k=>z.file(k).async('string')));
 if(Object.keys(pictures).length){OfficeArt.add(z,'ppt',pictures);ct=OfficeArt.types(ct)}
 let items=[{heading:d.title,body:d.subtitle||''},...d.sections];
 const emu=n=>Math.round(n*12700);
 items.forEach((s,i)=>{
 let index=1,photo=!!pictures[i],perLine=photo?46:70;
 function shape(x,y,w,h,fill,text='',size=16,col=t.ink,bold=false){
 let id=++index;
 return `<p:sp><p:nvSpPr><p:cNvPr id="${id}" name="Block ${id}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="${emu(x)}" y="${emu(y)}"/><a:ext cx="${emu(w)}" cy="${emu(h)}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>${fill?'<a:solidFill><a:srgbClr val="'+fill+'"/></a:solidFill>':'<a:noFill/>'}<a:ln><a:noFill/></a:ln></p:spPr>${text?`<p:txBody><a:bodyPr wrap="square" anchor="ctr" lIns="0" rIns="0" tIns="0" bIns="0"><a:normAutofit/></a:bodyPr><a:lstStyle/>${String(text).split('\n').map(line=>`<a:p><a:r><a:rPr sz="${size*100}" b="${bold?1:0}"><a:solidFill><a:srgbClr val="${col}"/></a:solidFill><a:latin typeface="${xml(bold?t.heading:t.body)}"/></a:rPr><a:t>${xml(line)}</a:t></a:r></a:p>`).join('')}</p:txBody>`:''}</p:sp>`
 }
 let color=i?t.ink:'FFFFFF',accent=i?t.accent:t.highlight;
 let content=shape(0,0,960,540,i?t.paper:t.ink)+shape(53,45,43,5,accent)+shape(112,32,670,29,null,i?d.title.slice(0,60):today(),14,accent,true)+shape(850,33,78,25,null,(i+1)+' / '+items.length,13,accent,true);
 if(i){
 content+=shape(53,82,840,108,null,s.heading,s.heading.length>55?28:35,color,true);
 let lines=s.body.split(/\n+/).filter(Boolean),total=lines.reduce((n,l)=>n+Math.ceil(l.length/perLine),0);
 let y=207;
 let chips=[...new Set((s.body.match(/#[0-9a-fA-F]{6}\b/g)||[]).map(v=>v.slice(1).toUpperCase()))].slice(0,8);
 if(chips.length){
   let swatch=(photo?520:830)/chips.length;
   chips.forEach((hex,j)=>{content+=shape(55+j*swatch,193,swatch-8,57,hex)});
   y=262
 }
 for(let line of lines){
 let h=(chips.length?225:278)*Math.ceil(line.length/perLine)/total;
 content+=shape(55,y+h/2-5,10,10,accent)+shape(86,y,photo?505:803,h,null,line,photo?(total>8?15:18):total>8?17:21,color);
 y+=h
 }
 }else if(photo)content+=shape(55,90,475,210,null,s.heading,s.heading.length>60?28:38,color,true)+shape(57,309,475,125,null,s.body,18,accent);
 else content+=shape(55,104,735,205,null,s.heading,s.heading.length>65?34:46,color,true)+shape(57,318,700,110,null,s.body,21,accent)+shape(855,125,105,325,t.accent)+shape(820,321,74,74,t.highlight);
 let num=i+1;
 if(photo)content+=OfficeArt.slide(i);
 z.file('ppt/slides/_rels/slide'+num+'.xml.rels',photo?OfficeArt.rel(layout,i,true):layout);
 z.file('ppt/slides/slide'+num+'.xml',template.replace('</p:spTree>',()=>content+'</p:spTree>'));
 if(i){
 
 deck=deck.replace('</p:sldIdLst>',`<p:sldId id="${256+i}" r:id="s${num}"/></p:sldIdLst>`);
 rels=rels.replace('</Relationships>',`<Relationship Id="s${num}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide${num}.xml"/></Relationships>`);
 ct=ct.replace('</Types>',`<Override PartName="/ppt/slides/slide${num}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/></Types>`)
 }
 });
 z.file(path,deck);z.file(links,rels);z.file(types,ct);return z
}

function col(n){return (n>=26?col(Math.floor(n/26)-1):'')+String.fromCharCode(65+n%26)}
async function workbookFile(d,t){
 let z=await base('xlsx'),rows=[d.columns,...d.rows],last=col(d.columns.length-1)+rows.length;
 let file='xl/worksheets/sheet1.xml';
 let widths=d.columns.map((_,j)=>`<col min="${j+1}" max="${j+1}" width="${Math.min(52,Math.max(14,...rows.map(row=>String(row[j]).length+4)))}" customWidth="1"/>`).join('');
 z.file(file,`<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><dimension ref="A1:${last}"/><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>${widths}</cols><sheetData>${rows.map((r,i)=>`<row r="${i+1}" ht="${i?28:32}" customHeight="1">${r.map((v,j)=>{
 let ref=col(j)+(i+1),style=i?2+i%2:1;
 return typeof v==='number'?`<c r="${ref}" s="${style}"><v>${v}</v></c>`:`<c r="${ref}" s="${style}" t="inlineStr"><is><t xml:space="preserve">${xml(v)}</t></is></c>`
 }).join('')}</row>`).join('')}</sheetData><autoFilter ref="A1:${last}"/></worksheet>`);
 z.file('xl/styles.xml',`<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts><fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>${[t.accent,t.paper].map(c=>'<fill><patternFill patternType="solid"><fgColor rgb="FF'+c+'"/></patternFill></fill>').join('')}</fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="4">${[0,2,0,3].map((f,k)=>`<xf fontId="${k===1?1:0}" numFmtId="0" borderId="0" fillId="${f}" xfId="0" applyFill="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>`).join('')}</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>`);return z
}
function csvFile(d){return '\ufeff'+[d.columns,...d.rows].map(row=>row.map(v=>'"'+(typeof v==='string'&&/^\s*[=+\-@]/.test(v)?"'":'')+String(v??'').replace(/"/g,'""')+'"').join(',')).join('\r\n')}
async function packageDoc(d,format,theme,pictures={}){
 validate(d,format);
 const name=(d.title.replace(/[^\p{L}\p{N}_-]+/gu,' ').trim().slice(0,72)||'OpenChat')+'.'+format;
 const owner=task;
 const stage=label=>{if(owner){if(task!==owner)throw Error('Stopped');step(label)}};
 let data;
 if(format==='pdf'){
   stage('Applying print layout · '+theme.id);
   const unicode=/[^\u0000-\u00ff\u2010-\u201f\u2022]/u.test([d.title,d.subtitle,...d.sections.flatMap(s=>[s.heading,s.body])].join(' '));
   if(owner)await new Promise(ok=>setTimeout(ok,35));
   stage('Rendering PDF pages');
   if(unicode)data=await call('pdf',{name,doc:d,theme,pictures});
   else data=encode(d.volume||Object.keys(pictures).length?printVolume(d,theme,pictures):pdfFile(d,theme));
   stage('Checking PDF pages');
   if(!unicode){
    const pages=await verifyPDF(data,d,pictures);
    stage('Checked '+pages+' PDF pages')
   }else if(!data?.startsWith('JVBER'))throw Error('Android could not finish the PDF.')
 }else if(format==='csv')data=encode(new TextEncoder().encode(csvFile(d)));
 else {
  stage('Assembling '+format.toUpperCase());
  const zip=await ({pptx:slidesFile,xlsx:workbookFile,docx:wordFile}[format])(d,theme,pictures);
  data=await zip.generateAsync({type:'base64',compression:'DEFLATE'});
  stage('Checking '+format.toUpperCase()+' file');
  const checked=await JSZip.loadAsync(data,{base64:true,checkCRC32:true});
  if(Object.keys(pictures).length!==Object.keys(checked.files).filter(k=>/\/media\/plate\d+\.jpg$/.test(k)).length)
    throw Error('Could not verify the embedded artwork.')
 }
 stage('Saving '+format.toUpperCase());
 const f=await call('saveFile',{name,data});
 try{
  await put('source.'+f.id,{doc:d,theme:theme.id,pictures});
  if(owner&&(owner.stopped||task!==owner))throw Error('Stopped')
 }catch(e){
  await call('deleteFile',{id:f.id});await call('remove',{key:'source.'+f.id});throw e
 }
 return f
}
async function review(html){
 const request=chat.turns.at(-2)?.text||'';
 const adjacent=/\bgrid\b/i.test(request)&&/\b(toggles?|flips?)\b/i.test(request)&&/\b(orthogonal|horizontal and vertical)\b/i.test(request)&&/\breset\b/i.test(request);
 const corners=adjacent&&/\bonly (?:the )?(?:four |4 )?corners (?:are )?(?:on|lit)/i.test(request);
 if(!/<html\b/i.test(html)||!/<\/html>/i.test(html))throw Error('Return complete HTML including opening and closing html tags.');
 for(let width of [390,1024]){
 step('Testing interactions in Android WebView · '+width+' px');meter('tools');
 let result=await call('review',{html,width,adjacent,corners,noScroll:/\b(without scrolling|no scrolling|one screen)\b/i.test(chat.turns.at(-2)?.text||''),numberKeys:/\b(number keys|numbered keys|keys? 1 (?:to|through) 9|keys? 1[-–]9)\b/i.test(chat.turns.at(-2)?.text||'')});checkStop();
 if(!result.actions||!result.checks||result.faults.length)throw Error('At '+width+'px: '+(result.faults.join(' / ')||'missing functional checks'));
 step('Passed '+result.actions+(result.actions===1?' action':' actions')+' and '+result.checks+(result.checks===1?' check':' checks')+' · '+result.width+' px')
 }
}
async function generate(out,q,bot,pictures){
 let theme=design(q),doc=schema[out],app=out==='html';
 const u=chat.turns.at(-2),brief=u.text,volume=Manuscript.plan(brief,out);
 const art=['pdf','docx','pptx'].includes(out)?Artwork.plan(brief,!!(u.files?.length||task.t.sources?.length||/\b(?:previous|prior|earlier|uploaded|attached)\b/i.test(brief))):{count:0};
 if(volume?.story&&state.theme==='Auto'&&!Object.keys(THEMES).some(k=>new RegExp('\\b'+k+'\\b','i').test(brief)))theme={id:'atelier',...THEMES.atelier};
 async function finish(d){
  const pictures=await Artwork.illustrate(d,theme,art,bot);
  checkStop();meter('tools');
  const cleaned=d.sections?{...d,sections:d.sections.map(({heading,body})=>({heading,body}))}:d;
  delete cleaned.art;
  return packageDoc(cleaned,out,theme,pictures)
 }
 if(volume){
  const book=await Manuscript.compose(volume,brief,q,bot,pictures,art,theme);
  validate(book,out);return finish(book)
 }
 const rules=doc?layoutRules(out,chat.turns.at(-2).text,q):null;
 const formatSchema=doc&&rules.fields.length?doc.slice(0,-1)+','+rules.fields.join(',')+'}':doc;
 let contract=doc?`Only JSON with this schema: ${formatSchema}. No markdown. Use polished, concrete content. Honor requested length, language and scope. Use meaningful examples, supporting detail and actionable conclusions. Never invent sources, dates or facts. ${rules.prompt}`:app?
 'Output code only, from <!DOCTYPE html> to </html>, with no surrounding commentary. Return one complete concise standalone HTML5 document with inline CSS and JS. Include a mobile viewport, responsive design, clear hierarchy, readable contrast, keyboard, pointer and touch controls and no remote resources. Build an original working product. Include a nonexecuting script with type="application/json" id="openchat-checks" containing an array of up to 20 meaningful test steps. Format example [{"click":"start"},{"input":"amount","value":"5"},{"click":"add"},{"expect":"total","text":"5"},{"click":"reset"},{"expect":"total","text":"0"}]. Refer to real visible DOM element IDs. Provide actual state changes, assertions on visible text and a reset path. For canvas games include a visible HTML status or score. For a grid game use real button elements in one grid container. Set aria-pressed on each tile and keep it synchronized with the state. Keep Reset reachable at all times. Prefer an inline win message over an overlay. Never set pointer-events:none on the body. Show move counts with correct singular and plural. Honor requested colors even on devices with a light system theme. Use a window or document keydown handler for keyboard controls. No simulated test outcomes. The app will execute these steps.':
 'Return just the complete '+out+' file contents. Do not surround the file in explanation or markdown fences.';
 if(doc&&task.t.sources?.some(s=>s.record)&&/\b(compare|comparison|differences|contrast)\b/i.test(chat.turns.at(-2)?.text||'')){
    contract+=' Compare the most relevant patent records directly on a common technical question. Start with a clear contrast using the actual evidence. Explain the material difference and implications, then the limits of the abstracts. Avoid a sequence of unrelated summaries. Use concise sections, no date ranges in headings, and cite each record as [source number] ID (indexed year). Use only the provided identifiers and years. Indexed publication years do not establish priority, filing dates or grant dates. Omit legal inferences. Qualify any earliest or latest record as limited to the reviewed sample.';
 }
 if(app&&/\bgrid\b/i.test(q)&&/\b(game|puzzle)\b/i.test(q)&&/\b(reset|restart)\b/i.test(q)){
    contract='Output only the complete self-contained HTML5 document. No introduction, markdown, testing scripts, or commentary. Build the requested grid game. The app automatically tests standalone square grids. Render a single grid container with one real button per tile and no wrapper elements. Every tile has an accessible label and aria-pressed reflecting its state. Use a separate, always clickable Reset button. Show the win as inline text. No overlays. Support keyboard input with a document keydown handler. Fit without scrolling at 390x844 and 1024x844. Use the requested colors regardless of OS theme. No external resources. Initialize from the same state and rendering function as Reset. Iterate HTML collections using Array.from, never children.forEach directly. Keep JavaScript concise and include only gameplay code. Use accurate singular and plural move labels. Ensure reset restores the exact initial state including classes and labels. Center the square board using equally sized tiles with even gaps. Render lit and unlit states consistently from first load via the same function. Show the win state only while the win condition holds, keeping Reset usable. Use high contrast labels.'
    if(/\b(toggles?|flips?)\b/i.test(q))contract+=' Use a single immutable, flat, row-major start array of booleans and a copy for current state. In render(), set button.setAttribute("aria-pressed",String(Boolean(state[i]))) and style [aria-pressed="true"]. Never use toggleAttribute for aria-pressed. Route clicks and keys through the exact same move function. No delayed state changes.'
 }
 if(doc)contract+=Artwork.instruction(art);
 let last='',error,ready;
 for(let attempt=0;attempt<3;attempt++){
 step((attempt?'Repairing ':'Creating ')+(doc?tools[out]+' · '+theme.id:tools[out]));
 let request=q+(attempt?'\nCorrect this failure and return the full replacement: '+error.message+(doc?'\nRecreate from the original requirements. '+rules.prompt:attempt===2?'\nThe previous implementation failed twice. Start from scratch and use a different implementation. Keep all requirements.':'\nPrevious draft:\n'+last.slice(0,36000)):'');
 let result=await model(bot,request,contract,false,14000,pictures);
 try{
 last=result.replace(/^```[\w-]*\s*\n/,'').replace(/\n```\s*$/,'').trim();
 if(doc){
 step('Checking content for '+out.toUpperCase());
 let parsed=rules.check(jsonReply(last));
 if(task.t.sources?.length)verifyReferences(parsed,task.t.sources,chat.turns.at(-2).text);
 validate(parsed,out);ready=parsed;break
 }
 if(app){
   last=standaloneHTML(last);
   try{await review(last)}catch(e){
    checkStop();
    const corrected=repairGameStartup(last,e.message);
    if(corrected===last)throw e;
    step('Repairing the game and retesting');
    last=corrected;await review(last)
   }
 }
 checkStop();return await saveText(app?'index.html':'OpenChat.'+(out==='python'?'py':out),last)
 }catch(e){checkStop();error=e;if(attempt<2)step('Draft needs revision · '+e.message.slice(0,125))}
 }
 if(ready)return finish(ready);
 throw Error('No file released. '+error.message)
}
async function pdfOpen(data){
 const pdf=await import('./vendor/reader/pdf.min.mjs');
 pdf.GlobalWorkerOptions.workerSrc=new URL('vendor/reader/pdf.worker.min.mjs',location.href).href;
 return pdf.getDocument({data:binary(data),isEvalSupported:false,useSystemFonts:true}).promise
}
async function officeText(data){
 let z=await JSZip.loadAsync(data,{base64:true}),items=Object.keys(z.files).filter(k=>/^(word\/document|ppt\/slides\/slide\d+|xl\/worksheets\/sheet\d+|xl\/sharedStrings)\.xml$/.test(k)).sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}));
 if(!items.length||items.length>180||items.reduce((s,k)=>s+z.files[k]._data.uncompressedSize,0)>24e6)throw Error('Unsupported or oversized Office file.');
 let parts=[],strings=[];
 for(let key of items){
 let doc=new DOMParser().parseFromString(await z.file(key).async('string'),'application/xml');
 const nodes=(name,root=doc)=>[...root.getElementsByTagNameNS('*',name)];
 if(key.includes('sharedStrings'))strings=nodes('si').map(n=>n.textContent);
 else if(key.includes('worksheets'))parts.push(nodes('row').map(r=>nodes('c',r).map(c=>c.getAttribute('t')==='s'?strings[Number(c.textContent)]:c.textContent).join('\t')).join('\n'));
 else parts.push(nodes('p').map(r=>nodes('t',r).map(n=>n.textContent).join('')).join('\n'))
 }
 return parts.join('\n\n')
}
async function extract(f){
 let data=await bytes(f),format=ext(f);
 if(format==='pdf'){
 let pdf=await pdfOpen(data),parts=[];
 try{for(let i=1;i<=Math.min(100,pdf.numPages);i++)parts.push((await (await pdf.getPage(i)).getTextContent()).items.map(t=>t.str).join(' '))}finally{await pdf.destroy()}
 if(!parts.join('').trim())throw Error('This PDF has no selectable text. Attach a page as an image.');
 return parts.join('\n')
 }
 if(['pptx','docx','xlsx'].includes(format))return officeText(data);
 if(!/^(py|txt|md|html|csv|tsv|js|css|xml|json|yaml|yml|java|c|h|cpp|ts|tsx|jsx|go|rs|kt|log|sql|rtf|svg)$/i.test(format))throw Error('This file type cannot be read on Android.');
 return decode(data)
}


let runningWorker,runReject;
function cancelRun(){
 runningWorker?.terminate();runningWorker=null;runReject?.(Error('Stopped'));runReject=null
}
function runCode(lang,code){
 cancelRun();
 return new Promise((resolve,reject)=>{
 const worker=runningWorker=new Worker(lang==='python'?'python-worker.js':'runner.js'),timer=setTimeout(()=>finish(Error('Execution timed out.')),35000);
 function finish(err,text){clearTimeout(timer);worker.terminate();if(worker===runningWorker){runningWorker=null;runReject=null}if(err)reject(err);else resolve(text)}
 runReject=finish;
 worker.onmessage=e=>{if(e.data.error)finish(Error(e.data.error));else finish(null,String(e.data.text).slice(0,64000))};
 worker.onerror=e=>finish(Error(e.message||'The local runtime could not start.'));
 if(lang==='python'){
   Promise.all(['pyodide.asm.wasm','pyodide-lock.json','python_stdlib.zip'].map(async file=>[file,await (await fetch('vendor/python/'+file)).arrayBuffer()])).then(items=>{
    if(worker===runningWorker)worker.postMessage({lang,code,runtime:Object.fromEntries(items)},items.map(it=>it[1]))
   }).catch(finish)
 }else worker.postMessage({lang,code})
 })
}
async function viewFile(f){
 let token=preview=f,format=ext(f),source=await read('source.'+f.id);
 if(preview!==token)return;
 if(format==='html'){preview=null;return call('preview',{html:await extract(f)})}
 let pane=$('aside');pane.hidden=false;
 pane.innerHTML=`<header><b class="grow cut">${esc(f.name)}</b>${source||!isImage(f)&&!['docx','pptx','xlsx','pdf'].includes(format)?btn('revise','pencil'):''}${btn('store','download')}${btn('dismiss','x')}</header><div class="paper"></div>`;
 icons();let body=$('.paper');
 if(isImage(f)){body.innerHTML=`<img alt="Preview" src="data:${mime(f)};base64,${await bytes(f)}">`;return}
 if(format==='pdf'){
 let pdf=await pdfOpen(await bytes(f));
 try{
 for(let i=1;i<=pdf.numPages&&preview===token;i++){
 let page=await pdf.getPage(i),canvas=document.createElement('canvas');
 let viewport=page.getViewport({scale:Math.min(2,body.clientWidth*devicePixelRatio/page.getViewport({scale:1}).width)});
 canvas.width=viewport.width;canvas.height=viewport.height;body.append(canvas);
 await page.render({canvasContext:canvas.getContext('2d'),viewport}).promise;page.cleanup();
 if(i%6===0&&i<pdf.numPages){
 let next=document.createElement('button');next.textContent='Show more pages';body.append(next);
 await new Promise(resolve=>{let check=setInterval(()=>{if(preview!==token){clearInterval(check);resolve()}},500);next.onclick=()=>{next.remove();clearInterval(check);resolve()}})
 }
 }
 }finally{await pdf.destroy()}return
 }
 if(source){
 const {doc:d,theme}=source,t=THEMES[theme];
 const plate=k=>source.pictures?.[k]?'<img alt="Illustration" style="display:block;max-width:65%;margin:16px auto" src="data:image/jpeg;base64,'+source.pictures[k]+'">':'';
 body.innerHTML='<p class="muted">Layout preview · '+esc(theme)+'</p>';
 if(d.columns)body.innerHTML+=tablePreview([d.columns,...d.rows]);
 else if(format==='pptx')body.innerHTML+=[{heading:d.title,body:d.subtitle},...d.sections].map((s,k)=>`<div class="slide" style="background:#${k?t.paper:t.ink};color:#${k?t.ink:'fff'};border-color:#${k?t.accent:t.highlight}"><small>${k+1} / ${d.sections.length+1}</small><h2>${esc(s.heading)}</h2>${plate(k)}${esc(s.body).replace(/\n/g,'<br>')}</div>`).join('');
 else body.innerHTML+=`<h1>${esc(d.title)}</h1><p>${esc(d.subtitle)}</p>${plate(0)}`+d.sections.map((s,k)=>`<h2>${esc(s.heading)}</h2>${plate(k+1)}${esc(s.body).replace(/\n/g,'<br>')}`).join('');
 }else if(['csv','tsv','xlsx'].includes(format))body.innerHTML=tablePreview(parseTable(await extract(f),format==='csv'?',':'\t'));
 else if(format==='md')markdown(body,await extract(f));
 else{body.innerHTML='<pre></pre>';body.querySelector('pre').textContent=await extract(f)}
}
function editor(f,text,source){
 preview=f;let pane=$('aside');pane.hidden=false;
 pane.innerHTML=`<header><b class="grow cut">${esc(f.name)}</b>${['py','js','html'].includes(ext(f))?btn('play','play'):''}${btn('saveEdit','save','Save copy')}${btn('dismiss','x')}</header><div class="paper"><textarea id="editing" spellcheck="false"></textarea></div>`;icons();
 $('#editing').value=source?JSON.stringify(source.doc,null,2):text
}
async function fileAction(a,id=''){
 let [i,k]=id.split('.'),f=chat.turns[i]?.files?.[k];
 switch(a){
 case 'download':return download(f);
 case 'view':return viewFile(f);
 case 'editFile':return editor(f,await extract(f),await read('source.'+f.id));
 case 'attachSaved':files.push(f);tags();icons();await draft();notify('Attached to your next message');return;
 case 'dismiss':closePreview();return;
 case 'store':return download(preview);
 case 'saveDraftFile':{
   let doc=files[+id];if(!doc)return;
   sheet(doc.name,btn('downloadDraft','download','Save to Android Files',id)+btn('viewDraft','eye','Preview',id)+btn('untagFile','x','Remove attachment',id));return
 }
 case 'downloadDraft':return download(files[+id]);
 case 'viewDraft':hide();return viewFile(files[+id]);
 case 'untagFile':hide();files.splice(+id,1);tags();icons();return draft();
 case 'revise':return editor(preview,await extract(preview),await read('source.'+preview.id));
 case 'workspace':document.body.classList.remove('drawer');sheet('New file',input('filename','Filename','Notes.md')+btn('make','file-plus','Create','','primary'));return;
 case 'make':{let name=val('filename');if(!/\.(md|py|js|txt|csv|html|json|css)$/i.test(name))throw Error('Use .md, .py, .js, .txt, .csv, .html, .json or .css');hide();return editor({name},'')}
 case 'saveEdit':{
 let text=$('#editing').value,s=preview.id&&await read('source.'+preview.id);
 if(!text.trim())throw Error('Enter some content first.');
 let copy=s?await packageDoc(JSON.parse(text),ext(preview),{...THEMES[s.theme],id:s.theme},s.pictures):await saveText(preview.name,text);
 files.push(copy);tags();icons();await draft();closePreview();notify('Saved a copy in the composer.');return
 }
 case 'play':if(ext(preview)==='html')return call('preview',{html:$('#editing').value});return runDialog(ext(preview)==='js'?'js':'python',$('#editing').value);
 case 'runner':sheet('Code runner',select('language','Language',['python','js'],'python')+area('program','Code','print("Hello, OpenChat!")',8)+btn('run','play','Run locally','','primary')+'<pre id="output"></pre>');return;
 case 'run':return runDialog(val('language'),$('#program').value);
 case 'cancelRun':cancelRun();return
 }
}
async function runDialog(lang,code){
 if(!$('#output'))sheet('Local output','<pre id="output"></pre>');
 let output=$('#output');output.style.whiteSpace='pre-wrap';output.style.padding='12px';output.textContent='Running…';
 if(!$('[data-act="cancelRun"]'))output.insertAdjacentHTML('afterend',btn('cancelRun','square','Stop'));
 icons();try{output.textContent=await runCode(lang,code)}catch(e){output.textContent=e.message}
}


// Numeric summaries are computed locally, before a model sees a table.
function parseTable(text,sep=','){
 let rows=[],row=[],cell='',quoted=false;
 text=text.replace(/^\ufeff/,'').replace(/\r\n?/g,'\n');
 if(!text.endsWith('\n'))text+='\n';
 for(let n=0;n<text.length;n++){
  let c=text[n];
  if(c==='"'&&quoted&&text[n+1]==='"'){cell+='"';n++;continue}
  if(c==='"'&&(quoted||!cell)){quoted=!quoted;continue}
  if(!quoted&&(c===sep||c==='\n')){
   row.push(cell);cell='';
   if(c==='\n'){if(row.some(v=>v.trim()))rows.push(row);row=[];if(rows.length>50000)throw Error('Split this table into files below 50,000 rows.')}
  }else cell+=c
 }
 if(quoted)throw Error('Check the closing quotes in the table.');
 return rows
}
function summarizeTable(rows){
 let [header,...data]=rows;if(!header||!data.length)return null;
 let nums=[];
 for(let i=0;i<Math.min(header.length,80);i++){
 let vals=data.map(r=>String(r[i]??'').trim()).filter(Boolean);
 if(!vals.length||!vals.every(v=>/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(v)&&isFinite(+v)))continue;
 let min=Infinity,max=-Infinity,total=0;
 for(let v of vals){v=Number(v);min=Math.min(min,v);max=Math.max(max,v);total+=v}
 if(!Number.isFinite(total))continue;
 nums.push({column:header[i],index:i,count:vals.length,missing:data.length-vals.length,min,max,sum:+total.toPrecision(12),mean:+(total/vals.length).toPrecision(12)})
 }
 return {rows:data.length,columns:header.length,numeric:nums}
}
function tablePreview(rows){
 let report=summarizeTable(rows);if(!report)return '<p>Empty table</p>';
 let first=report.numeric[0],chart='';
 if(first){
 let limit=Math.max(Math.abs(first.min),Math.abs(first.max),1e-12);
 chart=`<h3>${esc(first.column)}</h3><p class="muted">${report.rows} rows · Total ${first.sum} · Mean ${first.mean}</p>`+
 rows.slice(1,11).map((row,i)=>`<div class="row" style="margin:7px 0"><small class="cut" style="width:30%">${esc(first.index?row[0]:i+1)}</small><span class="grow"><span style="display:block;border-radius:3px;height:10px;background:var(--accent);width:${100*Math.abs(+row[first.index]||0)/limit}%"></span></span><small>${esc(row[first.index])}</small></div>`).join('')
 }
 return chart+`<div class="table"><table>${rows.slice(0,501).map((r,i)=>'<tr>'+r.map(v=>i?'<td>'+esc(v)+'</td>':'<th>'+esc(v)+'</th>').join('')+'</tr>').join('')}</table></div>`+(rows.length>501?'<small>First 500 rows shown.</small>':'')
}
