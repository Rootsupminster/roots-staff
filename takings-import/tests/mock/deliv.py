"""Tiny stand-in for Deliverect: sign-in page, then Analytics > Orders with the
weekly day-by-hour table, react-select style dropdowns (channel filter and View)
and week buttons. Channels with no orders that week show no table at all."""
import http.server, threading, urllib.parse, datetime as dt

LOGIN = """<html><body><h1>Welcome</h1><form onsubmit="return false">
<label for="e">Email address</label><input id="e" type="text">
<label for="p">Password</label><input id="p" type="password">
<button id="c">Continue</button></form><script>
document.getElementById('c').onclick=()=>{ if(document.getElementById('p').value==='right'){ document.cookie='s=1;path=/'; location.href=STATE_ORIGIN+'/dashboard/orders'; } };
</script></body></html>"""

ORDERS = """<html><body><main><h1>Orders</h1>
<div class="filters">
 <div class="list-select-filter-item__control" data-k="loc">Filter on locations</div>
 <div class="list-select-filter-item__control" data-k="ch">Filter on channels</div>
</div>
<div class="panel"><span>View</span>
 <div class="list-select-filter-item__control" data-k="view">Orders</div>
 <div><button class="week-selector__prev-week" aria-label="Previous Week">&lt;</button><span class="week-selector__date"></span><button class="week-selector__next-week">&gt;</button></div>
 <table id="grid"></table>
</div>
<div id="menu" style="display:none"></div></main><script>
const MON = new Date(%(y)d, %(m)d - 1, %(d)d); let off = 0, mode = 'Orders', sel = [];
const DATA = { 'Deliveroo': [[0,0,60,0,0,0,0],[0,0,0,0,25,0,0]], 'Uber Eats': [[0,0,41.5,202.25,0,0,0],[0,0,0,0,5,0,0]], 'Just Eat': [[0,0,0,0,0,0,0],[0,0,0,0,0,0,0]] };
const OPTS = { loc: ['Wholeslice'], ch: Object.keys(DATA), view: ['Orders','Revenue'] };
const f = d => String(d.getMonth()+1).padStart(2,'0')+'/'+String(d.getDate()).padStart(2,'0')+'/'+d.getFullYear();
const N = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'], M = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function vals(){ const chs = sel.length ? sel : Object.keys(DATA); return [0,1,2,3,4,5,6].map(i => chs.reduce((t,c)=>t+(DATA[c][off]||[0,0,0,0,0,0,0])[i],0)); }
function draw(){
  const s = new Date(MON); s.setDate(s.getDate() - 7*off); const e = new Date(s); e.setDate(e.getDate()+6);
  document.querySelector('.week-selector__date').textContent = f(s)+' - '+f(e);
  const v = vals(); document.getElementById('grid').innerHTML = '';
  if (!v.some(x => x)) return;   // no orders: no table
  let h = '<tr><td></td>' + N.map((n,i)=>{const d=new Date(s); d.setDate(d.getDate()+i); return '<td>'+n+' ('+M[d.getMonth()]+' '+d.getDate()+')</td>'}).join('') + '</tr>';
  for (let hr=0; hr<24; hr++) h += '<tr><td>'+hr+'</td>' + v.map(x => '<td>' + (mode==='Revenue' ? '£'+(hr===19 ? x : 0).toFixed(2) : (hr===19&&x?1:0)) + '</td>').join('') + '</tr>';
  setTimeout(()=>{ document.getElementById('grid').innerHTML = h; }, 300);
}
let openK = null;
document.querySelectorAll('.list-select-filter-item__control').forEach(c => c.addEventListener('mousedown', () => {
  openK = c.dataset.k; const m = document.getElementById('menu');
  m.innerHTML = OPTS[openK].map(o => '<div class="list-select-filter-item__option">'+o+'</div>').join(''); m.style.display='block';
  m.querySelectorAll('.list-select-filter-item__option').forEach(o => o.addEventListener('mousedown', () => {
    const t = o.textContent;
    if (openK === 'view') { mode = t; c.textContent = t; }
    if (openK === 'ch') { sel = sel.includes(t) ? sel.filter(x => x !== t) : sel.concat([t]); c.textContent = sel.length ? sel.join(', ') : 'Filter on channels'; }
    draw();
  }));
}));
document.body.addEventListener('keydown', e => { if (e.key === 'Escape') document.getElementById('menu').style.display='none'; });
document.querySelector('.week-selector__prev-week').onclick = () => { off++; draw(); };
document.querySelector('.week-selector__next-week').onclick = () => { off = Math.max(0, off-1); draw(); };
draw();
</script></body></html>"""

STATE = {"origin": "", "monday": dt.date(2026, 12, 7)}

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, body, code=200, headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items(): self.send_header(k, v)
        self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(body.encode())
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/u/login": return self._send(LOGIN.replace("STATE_ORIGIN", repr(STATE["origin"])))
        if u.path == "/dashboard/orders":
            if "s=1" not in (self.headers.get("Cookie") or ""):
                return self._send("", 302, {"Location": "/u/login"})
            m = STATE["monday"]
            return self._send(ORDERS % {"y": m.year, "m": m.month, "d": m.day})
        self._send("not found", 404)

def start(port):
    STATE["origin"] = f"http://127.0.0.1:{port}"
    s = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s
