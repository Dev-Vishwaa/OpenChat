(async()=>{
 const faults=window.__issues||[],wait=ms=>new Promise(done=>setTimeout(done,ms));
 let actions=0,checks=0;
 const visible=node=>node&&node.getClientRects().length&&getComputedStyle(node).visibility!=='hidden'&&getComputedStyle(node).display!=='none'&&Number(getComputedStyle(node).opacity)>0;
 const reachable=node=>{
    if(!visible(node)||node.disabled||getComputedStyle(node).pointerEvents==='none')return false;
    const r=node.getBoundingClientRect(), x=r.left+r.width/2, y=r.top+r.height/2;
    if(x<0||y<0||x>=innerWidth||y>=innerHeight)return false;
    return node.contains(document.elementFromPoint(x,y))
 };
 const activate=node=>{
   if(!reachable(node))throw Error('Control is hidden, covered or blocked for pointer input: '+(node.id||node.textContent.slice(0,30)));
   node.click();actions++
 };
 // Independent click/reset cycle for repeated tile controls, including grids created at run time.
 const exerciseGrid=async()=>{
   const selectors='button,[role=button],[role=gridcell],.tile,.cell,.square,.lantern,[data-index]';
   const group=new Map();
   for(let button of document.querySelectorAll(selectors)){
     if(!visible(button)||button.disabled)continue;
     const parent=button.parentElement;if(!group.has(parent))group.set(parent,[]);
     group.get(parent).push(button)
   }
   let board=[...group].sort((a,b)=>b[1].length-a[1].length).find(([,items])=>items.length>=4&&items.length<=100&&Math.sqrt(items.length)%1===0);
   function reset(){return [...document.querySelectorAll('button,[role=button]')].find(b=>reachable(b)&&/\b(reset|restart|play again|start over|try again)\b/i.test([b.id,b.textContent,b.getAttribute('aria-label')].join(' ')))}
   if(!board||!reset())return false;
   const [parent,tiles]=board;
   // Grouping uses direct siblings. A decorative .tile inside a button is not another move.
   const cells=()=>Array.from(parent.children).filter(child=>child.matches(selectors));
   const snapshot=()=>cells().map(b=>[b.textContent,b.className,b.getAttribute('aria-pressed'),b.getAttribute('data-state'),b.getAttribute('data-lit'),b.getAttribute('aria-label')].join(':')).join('|');
   const initial=snapshot();
   const bits=()=>cells().map(b=>b.hasAttribute('aria-pressed')?b.getAttribute('aria-pressed')==='true':b.classList.contains('lit')||b.classList.contains('on'));
   const original=bits(),side=Math.sqrt(tiles.length);
   const checkMove=index=>{
     if(!window.__qaAdjacent)return true;
     let after=bits();checks++;
     return after.length===original.length&&original.every((value,i)=>{
       const distance=Math.abs(Math.floor(i/side)-Math.floor(index/side))+Math.abs(i%side-index%side);
       return after[i]===(distance<=1?!value:value)
     })
   };
   if(window.__qaCorners){
     if(original.some((on,i)=>on!==([0,side-1,tiles.length-side,tiles.length-1].includes(i))))faults.push('Initial corners must be on. Other tiles must be off. Reflect state using aria-pressed. Observed row-major values: '+original.map(Number).join(''));
     checks++
   }
   if(window.__qaNoScroll&&document.documentElement.scrollHeight>innerHeight+5)faults.push('The initial game screen does not fit vertically.');
   if(tiles.some(tile=>!reachable(tile)))faults.push('One or more grid buttons cannot be tapped.');
   checks++;
   // A corner move must change game state and Reset must restore it.
   activate(tiles[0]);await wait(280);
   const cornerMove=snapshot();
   const firstCorrect=checkMove(0);
   if(cornerMove===initial)faults.push('First tile did not change the board.');
   checks++;
   const firstReset=reset();if(!firstReset)throw Error('Reset is not reachable after a corner move.');
   activate(firstReset);await wait(350);if(snapshot()!==initial)faults.push('Corner reset failed.');
   checks++;
   if(window.__qaAdjacent){
     activate(cells()[0]);await wait(300);
     const afterReset=checkMove(0);
     if(!firstCorrect&&afterReset)faults.push('Initial board is out of sync with Reset.');
     else if(!firstCorrect||!afterReset)faults.push('Corner click must toggle exactly the selected tile and its orthogonal neighbors.');
     const again=reset();if(!again)throw Error('Reset is not clickable on the second turn.');
     activate(again);await wait(300)
   }
   const index=Math.floor(tiles.length/2);
   activate(cells()[index]);await wait(540);inspect();
   if(!checkMove(index))faults.push('Center click must toggle itself and orthogonal neighbors.');
   const changed=snapshot();
   const updates=changed!==initial;
   if(!updates)faults.push('Selecting a middle tile did not change visible grid state.');
   checks++;
   const restart=reset();
   if(!restart)throw Error('No clickable Reset or Play Again after a move. Do not disable pointer events on body. Check overlays, z-index and button handlers.');
   activate(restart);await wait(360);inspect();
   if(snapshot()!==initial)faults.push('Reset did not restore initial grid state.');
   checks++;
   if(window.__qaKeys&&tiles.length<=9){
     let number=index+1;
     document.dispatchEvent(new KeyboardEvent('keydown',{key:String(number),code:'Digit'+number,bubbles:true,cancelable:true}));
     actions++;await wait(330);inspect();
     if(snapshot()!==changed)faults.push('The number key did not match the corresponding tile click.');
     checks++;
     const replay=reset();if(!replay)throw Error('No usable replay control after keyboard input.');activate(replay);await wait(360);if(snapshot()!==initial)faults.push('Replay did not restore initial state.');checks++
   }
   return true
 };
 const inspect=()=>{
  if(document.documentElement.scrollWidth>innerWidth+4)faults.push('Horizontal overflow at '+innerWidth+'px');
  if(!document.body||!document.body.getBoundingClientRect().height)faults.push('No visible page');
  for(let b of document.querySelectorAll('button,input,select')){
    let r=b.getBoundingClientRect();if(!r.width||!r.height)continue;
    if(r.right>innerWidth+3||r.left<-3)faults.push('Offscreen control '+b.id);
    if(b.tagName==='BUTTON'&&b.scrollWidth>b.clientWidth+4)faults.push('Clipped button '+b.id);
    if(b.tagName==='BUTTON'&&!b.children.length&&/reset|restart|replay/i.test(b.id+' '+b.className)){
      const range=document.createRange();range.selectNodeContents(b);
      const style=getComputedStyle(b);
      const needed=range.getBoundingClientRect().width+parseFloat(style.paddingLeft)+parseFloat(style.paddingRight);
      if(needed>b.clientWidth+3)faults.push('Reset label is wider than the button content box.');
    }
  }
 };
 try{
  inspect();
  let found=await exerciseGrid();
  if(window.__qaAdjacent&&!found)faults.push('Use one square grid of accessible buttons with aria-pressed and a separate reachable Reset button.');
  let testNode=document.querySelector('script#openchat-checks,script[data-openchat-checks]');
  let spec=[];
  if(testNode){
    try{spec=JSON.parse(testNode.textContent)}catch(e){if(!found)throw e}
  }
  let steps=spec?.steps??spec;
  // A prose test plan is not executable. A successful independent grid test
  // can stand alone. Valid additional assertions must also pass.
  const usable=s=>s&&[s.click,s.input,s.expect].filter(Boolean).length===1&&
    typeof (s.click||s.input||s.expect)==='string'&&(!s.expect||s.text!=null);
  if(found){
    // Optional generated plans can't replace or suppress the checks above.
    steps=Array.isArray(steps)?steps.filter(usable).slice(0,20):[];
  }else{
    if(!Array.isArray(steps)||!steps.length)throw Error('No functional checks. Add <script type="application/json" id="openchat-checks"> containing click and expect actions with real IDs.');
    if(steps.length>20||!steps.every(usable))throw Error('Provide up to 20 valid click, input or expect steps.');
  }
  for(let s of steps){
   let item=document.getElementById(s.click||s.expect||s.input);
   if(!item)throw Error('Check targets missing element '+JSON.stringify(s));
   if(s.click){
    let r=item.getBoundingClientRect();
    if(item.disabled||!r.width||!r.height)throw Error('Control not enabled or visible '+s.click);
    item.scrollIntoView({block:'nearest'});await wait(45);activate(item);await wait(Math.min(600,s.wait||110));inspect()
   }else if(s.input){
    item.value=s.value;item.dispatchEvent(new Event('input',{bubbles:true}));actions++;await wait(80)
   }else if(s.expect){
    let actual=(item.value??item.innerText??'').trim();
    if(s.text==null||s.text===''||!actual.includes(String(s.text)))faults.push('Expected '+s.expect+' to include '+s.text+' but found '+actual.slice(0,100));
    checks++
   }
  }
  if(!actions||!checks)faults.push('Missing interaction and expected result checks.');
 }catch(e){faults.push(e.message)}
 window.__ocResult={width:innerWidth,actions,checks,faults:[...new Set(faults)].slice(0,8)}
})()
