'use strict';

// Appearance is independent of the generated-document design in state.theme.
const Appearance=(()=>{
 const palettes=new Map([['Dark','Gray'],['blue-pink','Blue & Pink'],['blue-turquoise','Blue & Turquoise'],
  ['orange-amber','Orange & Amber'],['Light','Light'],['System','System']]);
 const systemLight=matchMedia('(prefers-color-scheme:light)');
 let lastSurface='';
 function apply(){
  if(!palettes.has(state.appearance))state.appearance='Dark';
  const selected=state.appearance;
  const light=selected==='Light'||(selected==='System'&&
   (window.Mobile?.prefersLight?Mobile.prefersLight():systemLight.matches));
  const theme=selected.includes('-')?selected:'gray';
  const body=document.body;
  body.dataset.theme=theme;
  body.classList.toggle('light',light);
  body.classList.toggle('ambient',state.ambient!==false);
  const surface=light?'light':theme;
  if(lastSurface!==surface){
   lastSurface=surface;
   if(window.Mobile?.surface)Mobile.surface(surface)
  }
 }
 function mount(){
  const cards=[...palettes].map(([key,label])=>
   `<label data-theme="${key==='Dark'?'gray':key}">
     <input type="radio" name="appearance" value="${key}" ${key===state.appearance?'checked':''}>
     <span class="theme-mark" aria-hidden="true"></span><span>${esc(label)}</span>
    </label>`).join('');
  $('#sheet header').insertAdjacentHTML('afterend',
   `<fieldset id="appearance"><legend>Theme</legend>${cards}</fieldset>
    <label class="ambient-option"><input type="checkbox" id="ambient" ${state.ambient===false?'':'checked'}>Ambient background</label>
    <h3>Provider settings</h3>`);
  $('#appearance').onchange=e=>{state.appearance=e.target.value;apply();meta().catch(warn)};
  $('#ambient').onchange=e=>{state.ambient=e.target.checked;apply();meta().catch(warn)}
 }
 systemLight.addEventListener('change',()=>{if(state.appearance==='System')apply()});
 return {apply,mount}
})();
