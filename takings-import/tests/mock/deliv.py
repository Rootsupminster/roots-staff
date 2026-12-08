"""Tiny stand-in for Deliverect: sign-in page, then Analytics > Orders with the
weekly day-by-hour table, a react-select style View switch and week buttons."""
import http.server, threading, urllib.parse, datetime as dt

LOGIN = """<html><body><h1>Welcome</h1><form onsubmit="return false">
<label for="e">Email address</label><input id="e" type="text">
<label for="p">Password</label><input id="p" type="password">
<button id="c">Continue</button></form><script>
document.getElementById('c').onclick=()=>{ if(document.getElementById('p').value==='right'){ document.cookie='s=1;path=/'; location.href=STATE_ORIGIN+'/dashboard/orders'; } };
</script></body></html>"""

ORDERS = """<html><body><main><h1>Orders</h1>
<div class="panel"><span>View</span>
 <div class="list-select-filter-item__control" id="ctl">Orders</div>
 <div id="menu" style="display:none"><div class="list-select-filter-item__option">Orders</div><div class="list-select-filter-item__option" id="rev">Revenue</div></div>
 <div><button class="week-selector__prev-week" aria-label="Previous Week">&lt;</button><span class="week-selector__date"></span><button class="week-selector__next-week">&gt;</button></div>
 <table id="grid"></table>
</div></main><script>
const MON = new Date(%(y)d, %(m)d - 1, %(d)d); let off = 0, mode = 'Orders';
const days = [0, 0, 101.5, 202.25, 0, 0, 0];   // Mon..Sun revenue this week
const prevw = [0, 0, 10, 20, 30, 40, 0];
const f = d => String(d.getMonth()+1).padStart(2,'0')+'/'+String(d.getDate()).padStart(2,'0')+'/'+d.getFullYear();
const N = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'], M = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function draw(){
  const s = new Date(MON); s.setDate(s.getDate() - 7*off); const e = new Date(s); e.setDate(e.getDate()+6);
  document.querySelector('.week-selector__date').textContent = f(s)+' - '+f(e);
  const vals = off === 0 ? days : prevw;
  let h = '<tr><td></td>' + N.map((n,i)=>{const d=new Date(s); d.setDate(d.getDate()+i); return '<td>'+n+' ('+M[d.getMonth()]+' '+d.getDate()+')</td>'}).join('') + '</tr>';
  for (let hr=0; hr<24; hr++) h += '<tr><td>'+hr+'</td>' + vals.map(v => '<td>' + (mode==='Revenue' ? '£'+(hr===19 ? v : 0).toFixed(2) : (hr===19&&v?1:0)) + '</td>').join('') + '</tr>';
  setTimeout(()=>{ document.getElementById('grid').innerHTML = h; }, 300);
}
document.getElementById('ctl').onclick = () => { document.getElementById('menu').style.display='block'; };
document.getElementById('rev').onclick = () => { mode='Revenue'; document.getElementById('ctl').textContent='Revenue'; document.getElementById('menu').style.display='none'; draw(); };
document.querySelector('.week-selector__prev-week').onclick = () => { off++; document.getElementById('grid').innerHTML=''; draw(); };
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
