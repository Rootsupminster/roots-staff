/* Roots Dish Costing – sign-in and data layer.
   The costing page was written against a small document-database interface (collection/doc/onSnapshot).
   This file provides that interface on top of Supabase (table public.costing_docs, managers only). */
(function(){
'use strict';
var SB_URL='https://vvhrtizoncwbuynbrczg.supabase.co';
var SB_KEY='sb_publishable_xOqrqL8x9zRexvIXeUZORg_NVw4vOMM';
var sb=window.supabase.createClient(SB_URL,SB_KEY,{auth:{persistSession:true,autoRefreshToken:true,storageKey:'roots-manager-auth'}});
var esc=function(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});};
var gate=document.getElementById('gate');
var me=null, readyResolve, ready=new Promise(function(r){readyResolve=r;});

/* ---------- sign-in (same logins as the manager app) ---------- */
function showGate(html){ gate.innerHTML=html; gate.hidden=false; }
function hideGate(){ gate.hidden=true; gate.innerHTML=''; }
function busy(msg){ showGate('<div class="gbox"><img src="../logo.png" alt="Roots"><div class="gsub">Dish Costing</div><p class="gmsg">'+esc(msg)+'</p></div>'); }
function signInForm(msg,ok,mode){
  var reset=mode==='reset', newpw=mode==='newpw';
  showGate('<div class="gbox"><img src="../logo.png" alt="Roots"><div class="gsub">Dish Costing</div><form id="gf" autocomplete="on">'+
    (newpw?'<h1>Set a new password</h1><label for="gpw">New password</label><input id="gpw" type="password" autocomplete="new-password" minlength="8" required>'
      :'<h1>'+(reset?'Reset your password':'Sign in')+'</h1><p>'+(reset?'We’ll email you a link to set a new password.':'Use your manager app login.')+'</p>'+
       '<label for="gem">Email</label><input id="gem" type="email" autocomplete="username" required>'+
       (reset?'':'<label for="gpw">Password</label><input id="gpw" type="password" autocomplete="current-password" required>'))+
    '<button class="ggo" type="submit">'+(newpw?'Save password':reset?'Send reset link':'Sign in')+'</button>'+
    '<div class="gerr'+(ok?' ok':'')+'">'+esc(msg||'')+'</div>'+
    (newpw?'':'<button type="button" class="glnk" id="gsw">'+(reset?'← Back to sign in':'Forgot password?')+'</button>')+
    '</form></div>');
  var f=document.getElementById('gf'), sw=document.getElementById('gsw');
  if(sw) sw.onclick=function(){ signInForm('',false,reset?'':'reset'); };
  f.onsubmit=function(e){
    e.preventDefault();
    var btn=f.querySelector('.ggo'), m=f.querySelector('.gerr'); btn.disabled=true; m.className='gerr'; m.textContent='';
    var p;
    if(newpw) p=sb.auth.updateUser({password:f.querySelector('#gpw').value}).then(function(r){ if(r.error) throw r.error; history.replaceState(null,'',location.pathname); return boot(); });
    else if(reset) p=sb.auth.resetPasswordForEmail(f.querySelector('#gem').value.trim(),{redirectTo:location.origin+location.pathname}).then(function(r){ if(r.error) throw r.error; signInForm('If that email has a login, a reset link is on its way.',true,'reset'); });
    else p=sb.auth.signInWithPassword({email:f.querySelector('#gem').value.trim(),password:f.querySelector('#gpw').value}).then(function(r){ if(r.error) throw r.error; return boot(); });
    p.catch(function(err){ btn.disabled=false; m.textContent=/invalid login/i.test(err.message||'')?'Email or password is wrong.':(err.message||'Something went wrong. Try again.'); });
  };
  var first=f.querySelector('input'); if(first) first.focus();
}
var started=false;
function boot(){
  return sb.auth.getSession().then(function(r){
    var session=r.data&&r.data.session;
    if(!session) return signInForm();
    if(started) return;
    busy('Loading…');
    return sb.rpc('rota_whoami').then(function(who){
      if(who.error) return signInForm('Can’t reach Roots. Check your connection and try again.');
      if(!who.data||!who.data.manager){ return sb.auth.signOut().then(function(){ signInForm('This login isn’t set up as a manager. Ask the owner to give you manager access.'); }); }
      me={name:who.data.name||session.user.email, email:session.user.email};
      return firstRunImport().then(loadAll).then(function(){
        started=true; hideGate();
        var a=document.getElementById('acctName'); if(a) a.textContent=me.name;
        readyResolve(true); schedulePoll();
      });
    });
  }).catch(function(){ signInForm('Couldn’t load the costing data. Try again.'); });
}
sb.auth.onAuthStateChange(function(ev){
  if(ev==='PASSWORD_RECOVERY') signInForm('',false,'newpw');
  if(ev==='SIGNED_OUT'&&started) location.replace(location.pathname);
});
document.addEventListener('click',function(e){ var t=e.target.closest&&e.target.closest('[data-gate="signout"]'); if(t){ e.preventDefault(); sb.auth.signOut(); } });

/* ---------- first run: bring the existing costings across (encrypted file, key held in the database for managers only) ---------- */
function b64(s){ var bin=atob(s), a=new Uint8Array(bin.length); for(var i=0;i<bin.length;i++) a[i]=bin.charCodeAt(i); return a; }
function firstRunImport(){
  return sb.from('costing_docs').select('id',{count:'exact',head:true}).eq('coll','ingredients').then(function(c){
    if(c.error) throw c.error;
    if(c.count>0) return;
    return sb.from('costing_docs').select('data').eq('coll','settings').eq('id','seedkey').maybeSingle().then(function(k){
      if(k.error) throw k.error;
      if(!k.data||!k.data.data||!k.data.data.key) return;
      busy('Bringing your dishes and prices across… this only happens once.');
      return fetch('seed.enc?v='+encodeURIComponent(k.data.data.v||'1'),{cache:'no-store'}).then(function(r){ if(!r.ok) throw new Error('seed'); return r.arrayBuffer(); }).then(function(buf){
        var u=new Uint8Array(buf);
        return crypto.subtle.importKey('raw',b64(k.data.data.key),'AES-GCM',false,['decrypt']).then(function(key){ return crypto.subtle.decrypt({name:'AES-GCM',iv:u.slice(0,12)},key,u.slice(12)); });
      }).then(function(plain){
        var docs=JSON.parse(new TextDecoder().decode(plain)), rows=Object.keys(docs).map(function(p){ var i=p.indexOf('/'); return {coll:p.slice(0,i),id:p.slice(i+1),data:docs[p]}; });
        var chain=Promise.resolve();
        for(var i=0;i<rows.length;i+=80)(function(part){ chain=chain.then(function(){ return sb.from('costing_docs').upsert(part,{onConflict:'coll,id',ignoreDuplicates:true}).then(function(r){ if(r.error) throw r.error; }); }); })(rows.slice(i,i+80));
        return chain.then(function(){ return sb.from('costing_docs').delete().eq('coll','settings').eq('id','seedkey'); });
      });
    });
  });
}

/* ---------- document store ---------- */
var COLLS=['ingredients','dishes','invoices','settings'];
var cache={}, stamps={}, listeners=[];
COLLS.forEach(function(c){ cache[c]=new Map(); });
function fetchRows(q){ // page through results, 1000 at a time
  var out=[];
  function page(from){ return q().range(from,from+999).then(function(r){ if(r.error) throw r.error; out=out.concat(r.data); return r.data.length===1000?page(from+1000):out; }); }
  return page(0);
}
function loadAll(){
  return fetchRows(function(){ return sb.from('costing_docs').select('coll,id,data,updated_at').neq('id','seedkey').order('coll').order('id'); }).then(function(rows){
    COLLS.forEach(function(c){ cache[c]=new Map(); }); stamps={};
    rows.forEach(function(r){ if(cache[r.coll]){ cache[r.coll].set(r.id,r.data); stamps[r.coll+'/'+r.id]=r.updated_at; } });
  });
}
var pollTimer=null, polling=false;
function schedulePoll(){ clearTimeout(pollTimer); pollTimer=setTimeout(poll,document.hidden?90000:20000); }
function poll(){
  if(polling) return; polling=true;
  fetchRows(function(){ return sb.from('costing_docs').select('coll,id,updated_at').neq('id','seedkey').order('coll').order('id'); }).then(function(rows){
    var seen={}, need={}, changed={};
    rows.forEach(function(r){ var k=r.coll+'/'+r.id; seen[k]=1; if(stamps[k]!==r.updated_at){ (need[r.coll]=need[r.coll]||[]).push(r.id); } });
    Object.keys(stamps).forEach(function(k){ if(!seen[k]&&!pending[k]){ var i=k.indexOf('/'), c=k.slice(0,i); cache[c].delete(k.slice(i+1)); delete stamps[k]; changed[c]=1; } });
    var jobs=[];
    Object.keys(need).forEach(function(c){
      for(var i=0;i<need[c].length;i+=100)(function(ids){
        jobs.push(sb.from('costing_docs').select('coll,id,data,updated_at').eq('coll',c).in('id',ids).then(function(r){
          if(r.error) throw r.error;
          r.data.forEach(function(d){ if(pending[d.coll+'/'+d.id]) return; cache[d.coll].set(d.id,d.data); stamps[d.coll+'/'+d.id]=d.updated_at; changed[d.coll]=1; });
        }));
      })(need[c].slice(i,i+100));
    });
    return Promise.all(jobs).then(function(){ Object.keys(changed).forEach(notify); });
  }).catch(function(){}).then(function(){ polling=false; schedulePoll(); });
}
document.addEventListener('visibilitychange',function(){ if(!document.hidden&&started) poll(); });
window.addEventListener('focus',function(){ if(started) poll(); });

function clone(o){ return JSON.parse(JSON.stringify(o)); }
function snapDoc(id,data){ return {id:id,exists:data!==undefined,data:function(){ return data===undefined?undefined:clone(data); }}; }
function notify(coll){
  listeners.forEach(function(l){
    if(l.coll!==coll) return;
    try{
      if(l.id!==undefined){ l.cb(snapDoc(l.id,cache[coll].get(l.id))); return; }
      var docs=[]; cache[coll].forEach(function(d,id){ docs.push(snapDoc(id,d)); });
      if(l.order){ var f=l.order[0], dir=l.order[1]==='desc'?-1:1; docs.sort(function(a,b){ var x=a.data()[f], y=b.data()[f]; return (x<y?-1:x>y?1:0)*dir; }); }
      if(l.limit) docs=docs.slice(0,l.limit);
      l.cb({docs:docs,size:docs.length,empty:!docs.length});
    }catch(e){ console.error(e); }
  });
}
function listen(l){ listeners.push(l); ready.then(function(){ notify.call(null,l.coll); }); return function(){ listeners=listeners.filter(function(x){ return x!==l; }); }; }
var pending={};
function fail(error){ var e=new Error(error.message||'write failed'); e.code=(error.code==='42501'||/row-level security/i.test(error.message||''))?'invalid_argument':'unavailable'; return e; }
function write(coll,id,data){
  var k=coll+'/'+id; pending[k]=(pending[k]||0)+1;
  return sb.from('costing_docs').upsert({coll:coll,id:id,data:data},{onConflict:'coll,id'}).select('updated_at').single().then(function(r){
    pending[k]--; if(!pending[k]) delete pending[k];
    if(r.error) throw fail(r.error);
    cache[coll].set(id,data); stamps[k]=r.data.updated_at; notify(coll);
  },function(e){ pending[k]--; if(!pending[k]) delete pending[k]; throw fail(e||{}); });
}
function docRef(coll,id){
  return {
    id:id,
    set:function(data){ return ready.then(function(){ return write(coll,id,clone(data)); }); },
    update:function(patch){ return ready.then(function(){ var cur=cache[coll].get(id); if(cur===undefined){ var e=new Error('not found'); e.code='not_found'; throw e; } return write(coll,id,Object.assign({},cur,clone(patch))); }); },
    delete:function(){ return ready.then(function(){ return sb.from('costing_docs').delete().eq('coll',coll).eq('id',id).then(function(r){ if(r.error) throw fail(r.error); cache[coll].delete(id); delete stamps[coll+'/'+id]; notify(coll); }); }); },
    get:function(){ return ready.then(function(){ return snapDoc(id,cache[coll].get(id)); }); },
    onSnapshot:function(cb){ return listen({coll:coll,id:id,cb:cb}); }
  };
}
function query(coll,order,limit){
  return {
    orderBy:function(f,dir){ return query(coll,[f,dir||'asc'],limit); },
    limit:function(n){ return query(coll,order,n); },
    doc:function(id){ return docRef(coll,id); },
    onSnapshot:function(cb){ return listen({coll:coll,order:order,limit:limit,cb:cb}); },
    get:function(){ return ready.then(function(){ var docs=[]; cache[coll].forEach(function(d,id){ docs.push(snapDoc(id,d)); }); return {docs:docs,size:docs.length,empty:!docs.length}; }); }
  };
}
var db={ collection:function(name){ return query(name); }, doc:function(path){ var i=path.indexOf('/'); return docRef(path.slice(0,i),path.slice(i+1)); } };
var user={ id:function(){ return ready.then(function(){ return me.name; }); }, can:function(){ return ready.then(function(){ return true; }); }, profiles:function(ids){ var o={}; ids.forEach(function(i){ o[i]={name:i}; }); return Promise.resolve(o); } };
var downloads={ save:function(o){ var a=document.createElement('a'); a.href=URL.createObjectURL(new Blob(['\ufeff'+o.data],{type:'text/csv'})); a.download=o.filename; document.body.appendChild(a); a.click(); setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); },500); return Promise.resolve(); } };
window.claude={ use:function(name){ return Promise.resolve(name==='db'?db:name==='user'?user:name==='downloads'?downloads:null); } };

if(/type=recovery/.test(location.hash)){ /* the PASSWORD_RECOVERY event shows the form */ } else boot();
})();
