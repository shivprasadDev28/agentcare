const { JSDOM } = require('jsdom'); const fs = require('fs');
const BASE = process.env.BASE_URL || 'http://127.0.0.1:8000', WEB = require('path').join(__dirname, '..', 'web');
let n=0; const ok=(c,m)=>{ if(!c){console.log('FAIL '+m);process.exit(1);} n++; console.log('PASS '+m); };
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,m,t=8000){const t0=Date.now();for(;;){let v;try{v=fn();}catch(_){}if(v)return v;if(Date.now()-t0>t)ok(false,'timeout: '+m);await sleep(100);}}
async function page(file,path){
  const html=fs.readFileSync(`${WEB}/${file}`,'utf8').replace(/<script src="https[^"]*"><\/script>/g,'').replace(/<link[^>]*>/g,'');
  const dom=new JSDOM(html,{url:BASE+path,runScripts:'outside-only',pretendToBeVisual:true}); const w=dom.window;
  for(const fm of w.document.forms) for(const el of fm.elements) if(el.name&&!(el.name in fm)) Object.defineProperty(fm,el.name,{get:()=>fm.elements[el.name]});
  w.fetch=(u,o)=>fetch(BASE+u,o); w.TextDecoder=TextDecoder;
  for(const s of [...html.matchAll(/<script src="(\/static\/[^"]+)"/g)].map(m=>m[1])) if(s!=='/static/tw-config.js') w.eval(fs.readFileSync(WEB+s.replace('/static','/static'),'utf8'));
  return w;
}
(async()=>{
  let w=await page('login.html','/login'); const f=w.document.getElementById('login-form');
  f.elements.email.value='nobody@example.com'; f.elements.password.value='Wrong12345'; f.requestSubmit();
  await until(()=>!w.document.getElementById('error').classList.contains('hidden'),'login error appears');
  ok(/Incorrect email or password/.test(w.document.getElementById('error').textContent),'wrong password message is specific');
  f.elements.email.value=''; f.requestSubmit(); await sleep(200);
  ok(/Enter your email and password/.test(w.document.getElementById('error').textContent),'empty fields caught client-side');
  const t=w.document.querySelector('[data-toggle]'); const inp=w.document.getElementById(t.dataset.toggle); t.click(); ok(inp.type==='text','show-password toggle works');

  w=await page('register.html','/register'); const r=w.document.getElementById('register-form');
  console.log('   register fields:',[...r.elements].map(e=>e.name).filter(Boolean).join(','));
  r.elements.name.value='Meena'; r.elements.email.value='meena'+Date.now()+'@example.com'; r.elements.password.value='short'; r.elements.age.value='30';
  const g=r.querySelector('[name=gender]'); if(g&&g.tagName==='SELECT') g.value='female'; else (r.querySelector('[name=gender][value=female]')||{}).checked=true;
  r.requestSubmit(); await until(()=>!w.document.getElementById('error').classList.contains('hidden'),'weak password rejected');
  console.log('   message:',w.document.getElementById('error').textContent);
  r.elements.password.value='Strong123'; r.elements.age.value='200'; r.requestSubmit(); await sleep(300);
  console.log('   age 200 ->',w.document.getElementById('error').textContent);
  ok(!w.document.getElementById('error').classList.contains('hidden'),'invalid age rejected');
  r.elements.age.value='30'; r.requestSubmit(); await sleep(300);
  ok(/not a medical diagnosis/.test(w.document.getElementById('error').textContent),'consent checkbox is required');
  w.document.getElementById('agree').checked=true; r.requestSubmit(); await sleep(1500);
  const reg=await fetch(BASE+'/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:r.elements.email.value,password:'Strong123'})});
  ok(reg.status===200,'account created by the form can sign in');
  console.log(`\nALL ${n} AUTH PAGE CHECKS PASSED`); process.exit(0);
})().catch(e=>{console.error(e.message);process.exit(1)});
