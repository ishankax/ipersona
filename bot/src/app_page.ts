/** The web chat page served at /app (single file, no build step). */
export const APP_HTML = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>iPersona</title>
<style>
:root{--bg:#0f1115;--panel:#181b22;--me:#2b5cff;--them:#262a33;--fg:#e8e8ea;--muted:#8a8f9c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.4 -apple-system,system-ui,sans-serif;height:100dvh;display:flex;flex-direction:column}
header{display:flex;gap:12px;align-items:center;padding:10px 14px;background:var(--panel);border-bottom:1px solid #22262f}
header select,header button{background:#22262f;color:var(--fg);border:1px solid #333;border-radius:8px;padding:6px 10px;font-size:14px}
#log{flex:1;overflow:auto;padding:14px;display:flex;flex-direction:column;gap:6px}
.m{max-width:78%;padding:8px 12px;border-radius:16px;white-space:pre-wrap;word-wrap:break-word}
.me{align-self:flex-end;background:var(--me)}.them{align-self:flex-start;background:var(--them)}
.t{font-size:11px;color:var(--muted);margin:0 6px}
form{display:flex;gap:8px;padding:10px 14px;background:var(--panel);border-top:1px solid #22262f}
input{flex:1;background:#0f1115;color:var(--fg);border:1px solid #333;border-radius:20px;padding:10px 14px;font-size:16px}
form button{background:var(--me);color:#fff;border:0;border-radius:20px;padding:10px 16px}
#gallery{display:none;flex:1;overflow:auto;padding:14px;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:8px}
#gallery img,#gallery video{width:100%;border-radius:10px;background:#000}
.status{color:var(--muted);font-size:13px;padding:0 14px 6px}
</style></head><body>
<header><strong>iPersona</strong>
<select id="persona"></select>
<button id="tabChat">chat</button><button id="tabGallery">gallery</button>
<span id="who" class="t"></span></header>
<div id="log"></div>
<div id="gallery"></div>
<div class="status" id="status"></div>
<form id="f"><input id="txt" autocomplete="off" placeholder="type like you text…"><button>send</button></form>
<script>
const $=s=>document.querySelector(s);const log=$('#log'),gal=$('#gallery'),st=$('#status');
const api=(p,o)=>fetch('/app/api'+p,o).then(r=>r.ok?r.json():r.json().then(j=>{throw new Error(j.error||r.status)}));
function add(role,text,ts){const d=document.createElement('div');d.className='m '+(role==='user'?'me':'them');d.textContent=text;log.appendChild(d);
 if(ts){const t=document.createElement('div');t.className='t';t.textContent=new Date(ts*1000).toLocaleString();t.style.alignSelf=d.style.alignSelf||(role==='user'?'flex-end':'flex-start');log.appendChild(t)}log.scrollTop=log.scrollHeight}
async function load(){const s=await api('/state');$('#who').textContent=s.email||'';const sel=$('#persona');sel.innerHTML='';
 for(const p of s.personas){const o=document.createElement('option');o.value=p;o.textContent=p;if(p===s.persona)o.selected=true;sel.appendChild(o)}
 log.innerHTML='';for(const m of s.history)add(m.role,m.text,m.ts)}
$('#persona').onchange=async e=>{await api('/persona',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({persona:e.target.value})});await load()};
$('#f').onsubmit=async e=>{e.preventDefault();const t=$('#txt').value.trim();if(!t)return;$('#txt').value='';add('user',t);st.textContent='typing…';
 try{const r=await api('/chat',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({text:t})});
  for(const p of r.parts){await new Promise(res=>setTimeout(res,Math.min(p.pauseMs,1500)));add('assistant',p.text)}
  if(r.media){const d=document.createElement('div');d.className='m them';d.innerHTML=r.media.kind==='video'?'<video controls src="/media/'+r.media.id+'"></video>':'<img src="/media/'+r.media.id+'">';log.appendChild(d)}
  st.textContent=r.ms>8000?'(that took '+Math.round(r.ms/1000)+' s — the GPU was waking up)':''}
 catch(err){st.textContent='error: '+err.message}};
$('#tabChat').onclick=()=>{gal.style.display='none';log.style.display='flex'};
$('#tabGallery').onclick=async()=>{log.style.display='none';gal.style.display='grid';gal.innerHTML='';const r=await api('/media');
 for(const m of r.media){const el=document.createElement(m.kind==='video'?'video':'img');el.src='/media/'+m.id;if(m.kind==='video')el.controls=true;el.title=m.filename+' ('+m.tags+')';gal.appendChild(el)}};
load().catch(e=>st.textContent='error: '+e.message);
</script></body></html>`;
