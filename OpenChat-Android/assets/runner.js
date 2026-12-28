'use strict';
const send=postMessage.bind(self);
let output='';
const log=(...args)=>{if(output.length<64000)output+=args.join(' ')+'\n'};
self.onmessage=async({data})=>{
 try{
  if(data.lang==='python'){
    self.fetch=async input=>{
      const file=new URL(String(input)).pathname.split('/').pop(),payload=data.runtime[file];
      if(!payload)throw Error('Only bundled Python packages are available.');
      return new Response(payload,{headers:{'Content-Type':file.endsWith('.wasm')?'application/wasm':file.endsWith('.json')?'application/json':'application/zip'}})
    };
    const py=await loadPyodide({indexURL:new URL('vendor/python/',location.href).href,stdout:log,stderr:log});
    const value=await py.runPythonAsync(data.code);
    if(value!==undefined)log(String(value))
  }else{
    const fn=new Function('console','"use strict";return (async()=>{\n'+data.code+'\n})();');
    const result=await fn(Object.freeze({log,error:log,warn:log,info:log}));
    if(result!==undefined)log(result)
  }
  send({text:output||'Finished without output.'})
 }catch(e){send({error:String(e).slice(-2500)})}
}
