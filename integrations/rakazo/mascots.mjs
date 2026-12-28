// Offline orthographic mesh renderer. Run with Node to regenerate both local UI sprite sets.
import { deflateSync, crc32 } from 'node:zlib';
import { copyFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root=fileURLToPath(new URL('../../',import.meta.url));
const out=resolve(root,'frontend/mascots');
const mirror=resolve(root,'integrations/rakazo/runtime/apps/web/public/mascots');
const {sin,cos,PI,sqrt,pow,abs,max,min}=Math;
// Each 12-pose row covers 200 ms at 60 fps. Slightly shorter loops keep the bots lively.
const loops={scout:16,lead:20,artist:18,researcher:21,coder:15};
const sides=Object.keys(loops);
const colors=[0x24dbac,0x428dfd,0xff558b,0xa56bff,0xff9c31];
const tau=2*PI, N=120, S=N*2, cols=12;
const light=0xf7fcff, gold=0xffbf37, rim=0x374259, dark=0x152035;
const unit=([x,y,z])=>{const l=Math.hypot(x,y,z)||1;return [x/l,y/l,z/l]};
const sp=(x,e)=>Math.sign(x)*abs(x)**e;
const tilt=([x,y,z],a,b,c)=>{
  [y,z]=[y*cos(a)-z*sin(a),z*cos(a)+y*sin(a)];
  [x,z]=[x*cos(b)+z*sin(b),z*cos(b)-x*sin(b)];
  return [x*cos(c)-y*sin(c),x*sin(c)+y*cos(c),z];
};
function frame(k,t) {
  const zbuf=new Float32Array(S*S).fill(-10), rgb=new Uint8ClampedArray(3*S*S);
  const base=colors[k], phase=t*tau;
  const bob=.038*sin(phase), gaze=.26*sin(phase+.3*k), nod=.075*cos(phase*2+.6*k);
  const roll=[.105,.055,.125,.07,.06][k]*sin(phase+.4);
  const closing=max(0,1-abs(t-(.31+k*.0625))/.054);
  const blink=1-.93*closing*closing*(3-2*closing);
  let head=false;
  function transform(p,n=false) {
    let [x,y,z]=p;
    if(head) {
      [x,y,z]=tilt([x,y-(n?0:.03),z],nod,gaze,roll);
      if(!n)y+=.03;
    }
    [x,y,z]=tilt([x,y,z],.07,-.11,.025*cos(phase));
    return n?[x,y,z]:[S*(.5+x*.459),S*(.515-(y+bob)*.459),z];
  }
  function triangle(a,b,c,color,finish){
    const bx=b[0]-a[0],by=b[1]-a[1],cx=c[0]-a[0],cy=c[1]-a[1],det=bx*cy-cx*by;
    if(abs(det)<1e-6)return;
    const xmax=min(S-1,Math.ceil(max(a[0],b[0],c[0]))),ymax=min(S-1,Math.ceil(max(a[1],b[1],c[1])));
    const xmin=max(0,Math.floor(min(a[0],b[0],c[0]))),ymin=max(0,Math.floor(min(a[1],b[1],c[1])));
    for(let y=ymin;y<=ymax;y++)for(let x=xmin;x<=xmax;x++){
      const dx=x-a[0],dy=y-a[1],v=(cy*dx-cx*dy)/det,w=(bx*dy-by*dx)/det,u=1-v-w;
      if(u<-.00001||v<-.00001||w<-.00001)continue;
      const i=y*S+x,z=u*a[2]+v*b[2]+w*c[2];
      if(z<=zbuf[i])continue;
      zbuf[i]=z;
      let nx=u*a[3]+v*b[3]+w*c[3],ny=u*a[4]+v*b[4]+w*c[4],nz=u*a[5]+v*b[5]+w*c[5];
      const inv=1/(sqrt(nx*nx+ny*ny+nz*nz)||1);
      nx*=inv;ny*=inv;nz*=inv;
      const key=max(0,-nx*.48+ny*.68+nz*.55);
      const diffuse=.54+.58*key+.14*ny+.08*max(0,nx);
      const rimLight=pow(max(0,1-abs(nz)),3);
      const half=max(0,-nx*.31+ny*.435+nz*.845);
      const soft=pow(half,13)*.13,pin=pow(half,82)*.45;
      const glint=pow(max(0,nx*.77+ny*.36+nz*.52),20);
      const visor=finish==='glass',emissive=finish==='light';
      const shine=emissive?0:255*(soft+pin*(visor?.13:1)+glint*.41+rimLight*.19);
      const albedo=emissive?1:diffuse*(visor?.67:1);
      const band=visor?max(0,.6-y/S)*55:0;
      rgb[i*3]=((color>>16)&255)*albedo + shine+band*.57;
      rgb[i*3+1]=((color>>8)&255)*albedo + shine+band*.82;
      rgb[i*3+2]=(color&255)*albedo + shine+band+rimLight*13;
    }
  }
  // Superellipsoids with analytic normals, or toroidal metal rims.
  function shape(pos,r,color,e=.8,angles=[0,0,0],finish='',ring=0) {
    const n=r[0]>.39||ring?40:24, m=ring?16:n/2;
    const [a,b,c]=angles;
    let last;
    for(let j=0;j<=m;j++){
      const row=[], lat=ring?tau*j/m:PI*(j/m-.5);
      const cl=cos(lat),sl=sin(lat);
      for(let i=0;i<=n;i++){
        const lon=tau*i/n, co=cos(lon),si=sin(lon);
        const q=ring?[(r[0]+ring*cl)*co,(r[1]+ring*cl)*si,ring*sl]:
          [r[0]*sp(cl*co,e),r[1]*sp(sl,e),r[2]*sp(cl*si,e)];
        const normal=ring?[co*cl,si*cl,sl]:
          unit([sp(cl*co,2-e)/r[0],sp(sl,2-e)/r[1],sp(cl*si,2-e)/r[2]]);
        const v=tilt(q,a,b,c);
        const p=transform([pos[0]+v[0],pos[1]+v[1],pos[2]+v[2]]);
        row.push([...p,...transform(tilt(normal,a,b,c),true)]);
        if(i&&j){
          triangle(last[i-1],last[i],row[i],color,finish);
          triangle(last[i-1],row[i],row[i-1],color,finish);
        }
      }
      last=row;
    }
  }
  const oval=(x,y,z,rx,ry,rz,c,e=1,a=0,finish='')=>shape([x,y,z],[rx,ry,rz],c,e,[0,0,a],finish);
  const hoop=(x,y,z,r,w,c)=>shape([x,y,z],[r,r,1],c,1,[0,0,0],'',w);
  // Ceramic torso, magnetic wrists and two hovering feet.
  for(const sign of [-1,1]){
    oval(sign*.202,-.837,-.004,.159,.094,.164,rim,.75);
    const swing=.15*cos(phase+.5*k)*sign;
    oval(sign*.489,-.577+swing*.32,.025,.122,.202,.158,base,.87,sign*(.56+swing));
  }
  oval(0,-.596,.009,.368,.255,.3,base,.79);
  oval(0,-.61,.258,.175,.082,.06,dark,.82);
  oval(0,-.617,.316,.087,.025,.018,light,.85,0,'light');
  head=true;
  const exponent=[.85,.69,.88,.84,.59][k];
  for(const s of [-1,1]){
    oval(s*.735,.022,-.014,.128,.204,.181,k===4?dark:base,.78);
    oval(s*.788,.025,.008,.073,.14,.16,k===4?rim:light,.92);
  }
  oval(0,.035,0,.758,.536,.55,base,exponent);
  oval(0,.003,.273,.642,.394,.35,0x232e43,.78);
  oval(0,.008,.316,.611,.357,.342,0x0a1323,.79,0,'glass');
  for(const s of [-1,1]){
    const x=s*.223;
    oval(x,.019,.645,.065,.128*blink,.044,light,.84,0,'light');
    oval(x-.009,.019+.07*blink,.682,.028,.028*blink,.012,0xffffff,1,0,'light');
    if(k===2||k===0)oval(s*.397,-.106,.572,.055,.026,.014,k===0?0x41e6be:0xff89ae,1,0,'light');
  }
  if(k===0){
    // Sprout.
    const sw=.14*sin(phase+.65);
    oval(.004,.63,-.01,.045,.18,.045,0x178764,1,sw);
    oval(-.158,.776,.014,.223,.107,.093,0x63e696,.81,-.52+sw);
    oval(.145,.717,.06,.206,.108,.095,0xb1f766,.75,.39+sw);
  }
  if(k===1){
    // Three polished crown tips.
    oval(0,.55,.036,.393,.113,.32,gold,.58);
    for(const x of [-.285,0,.285]){
      oval(x,.69,.09,.101,x?.168:.23,.135,gold,.94,-x*.82);
      oval(x*1.12,x?.846:.907,.09,.069,.069,.069,0xffe180);
    }
    oval(0,.60,.345,.07,.077,.041,0x348cfa,.82);
  }
  if(k===2){
    // Angled velvet beret and pip.
    oval(-.06,.528,-.008,.554,.147,.424,0x872754,.78,.16);
    oval(-.132,.664,-.046,.574,.225,.455,0xfd466c,.95,.19);
    oval(-.234,.868,.0,.06,.1,.071,0x92203e,1,.45);
    oval(.23,.635,.34,.069,.069,.024,gold);
  }
  if(k===3){
    // Floating brass lens and aerial.
    oval(-.31,.625,0,.028,.203,.036,rim,1,.41);
    oval(-.389,.807,0,.114,.114,.114,0xe5bdff);
    hoop(.224,.025,.667,.215,.043,0xf9bb49);
    oval(.464,-.219,.669,.046,.142,.048,gold,.74,.76);
    oval(.539,-.304,.675,.064,.121,.064,0xa769fe,.73,.76);
  }
  if(k===4){
    // Padded monitor headphones with an adjustable microphone.
    for(const s of [-1,1]){
      oval(s*.783,.064,.062,.12,.309,.238,0x27334a,.65);
      oval(s*.853,.08,.159,.065,.192,.114,gold,.77);
    }
    shape([0,.074,-.148],[.758,.648,0],rim,1,[0,0,0],'',.065);
    oval(.574,-.208,.493,.037,.268,.057,rim,.92,-.96);
    oval(.366,-.322,.638,.109,.069,.06,gold,.68);
  }
  // Short-range screen-space occlusion, followed by alpha-aware supersampling.
  const pixels=Buffer.alloc(N*N*4);
  for(let y=0;y<S;y+=2)for(let x=0;x<S;x+=2){
    let red=0,green=0,blue=0,alpha=0;
    for(const i of [y*S+x,y*S+x+1,(y+1)*S+x,(y+1)*S+x+1]){
      if(zbuf[i]<-5)continue;
      let occl=0;
      for(const off of [4,-4,-6*S,5*S,3*S+4,-3*S-4,12,-12,-13*S,-8*S+9]){
        const dz=zbuf[i+off]-zbuf[i];
        if(dz>.035&&dz<.52)occl+=min(.057,dz*.41);
      }
      red+=rgb[i*3]*(1-occl);green+=rgb[i*3+1]*(1-occl);blue+=rgb[i*3+2]*(1-occl*.8);alpha++;
    }
    const i=y*S+x*2;
    if(alpha){pixels[i]=red/alpha;pixels[i+1]=green/alpha;pixels[i+2]=blue/alpha;pixels[i+3]=255*alpha/4;}
  }
  return pixels;
}
function png(cols,rows,frames) {
  const w=cols*N,h=rows*N,row=4*w+1;
  const header=Buffer.alloc(13);
  header.writeUInt32BE(w,0); header.writeUInt32BE(h,4); header[8]=8;header[9]=6;
  const image=Buffer.alloc(row*h);
  frames.forEach((pixels,index)=>{
    for(let y=0;y<N;y++){
      const start=(Math.floor(index/cols)*N+y)*row+1+(index%cols)*N*4;
      pixels.copy(image,start,y*N*4,(y+1)*N*4);
    }
  });
  for(let y=h-1;y>=0;y--){
    const a=y*row;image[a]=1;
    for(let j=row-1;j>=5;j--)image[a+j]-=image[a+j-4];
  }
  function chunk(name,body){
    const bytes=Buffer.alloc(body.length+12);
    bytes.writeUInt32BE(body.length);bytes.write(name,4);body.copy(bytes,8);
    bytes.writeUInt32BE(crc32(bytes.subarray(4,-4)),body.length+8);return bytes;
  }
  return Buffer.concat([Buffer.from('89504e470d0a1a0a','hex'),chunk('IHDR',header),
    chunk('IDAT',deflateSync(image,{level:9})),chunk('IEND',Buffer.alloc(0))]);
}
for(const dir of [out,mirror])mkdirSync(dir,{recursive:true});
const preview=sides.flatMap((_,k)=>[frame(k,.01),frame(k,.28),frame(k,.71)]);
writeFileSync(resolve(root,'verification/mascots.png'),png(3,sides.length,preview));
if(!process.argv.includes('--preview')){
  copyFileSync(resolve(root,'frontend/logo.jpg'),resolve(mirror,'openchat.jpg'));
  const rules=['/* Generated by integrations/rakazo/mascots.mjs. */'];
  sides.forEach((name,k)=>{
    const rows=loops[name], total=cols*rows;
    const frames=Array.from({length:total},(_,i)=>frame(k,i/total));
    const sheet=png(cols,rows,frames), still=png(1,1,[frames[0]]);
    for(const dir of [out,mirror]){
      writeFileSync(resolve(dir,name+'-60.png'),sheet);
      writeFileSync(resolve(dir,name+'-still.png'),still);
    }
    rules.push(`.oc-mascot[data-mascot=${name}] {--oc-rows:${rows};--oc-sheet:url("${name}-60.png?r=${rows}");--oc-still:url("${name}-still.png")}`);
    console.log(name,total,'poses',sheet.length,'bytes');
  });
  for(const dir of [out,mirror])writeFileSync(resolve(dir,'frames.css'),rules.join('\n')+'\n');
  copyFileSync(resolve(out,'avatars.css'),resolve(mirror,'avatars.css'));
}
