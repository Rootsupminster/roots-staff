"""Tiny stand-in for Yetipay Basecamp: sign-in form, then End of day reports.
Like the real page, a day's details appear when its card is clicked, and the
In person / MOTO / Tips breakdown appears when "Total sales" is clicked."""
import http.server, threading, urllib.parse

SIGNIN = """<html><body><main><h2>Sign In</h2>
<label for="e">Email</label><input id="e" type="text">
<label for="p">Password</label><input id="p" type="password">
<button id="b" disabled>Sign In</button></main><script>
const e=document.getElementById('e'),p=document.getElementById('p'),b=document.getElementById('b');
const upd=()=>{b.disabled=!(e.value&&p.value)}; e.oninput=upd; p.oninput=upd;
b.onclick=()=>{ if(p.value==='right'){document.cookie='s=1;path=/';location.href='/eod-reports'} };
</script></body></html>"""

def card(d, s, e, total, tips):
    return f"""<div class="v-card"><div class="hd">{d}<div>Roots</div><div>Start: {s}</div><div>End: {e}</div>
<div>Total</div><div>£{total}</div></div>
<div class="more" style="display:none"><div class="ts">Total sales £{total}</div>
<table class="bd" style="display:none"><tr><td>In person</td><td>10</td><td>£1.00</td></tr>
<tr><td>└ Tips</td><td>3</td><td>£{tips}</td></tr><tr><td>Refunds</td><td>0</td><td>- £0.00</td></tr></table>
<div>MC £1.00</div></div></div>"""

EOD = """<html><body><main><h1>End of day reports</h1>%s""" + \
    card("07 DEC 2026", "07 Dec 2026, 02:00", "08 Dec 2026, 02:00", "1,111.11", "11.11") + \
    card("06 DEC 2026", "06 Dec 2026, 13:14", "07 Dec 2026, 02:00", "200.00", "5.00") + \
    card("06 DEC 2026", "06 Dec 2026, 02:00", "06 Dec 2026, 13:14", "300.50", "0.50") + \
    """</main><script>
document.querySelectorAll('.v-card').forEach(c=>{
  c.querySelector('.hd').onclick=()=>{c.querySelector('.more').style.display='block'};
  c.querySelector('.ts').onclick=()=>{c.querySelector('.bd').style.display='table'};
});</script></body></html>"""
BOX = """<label for="s">Choose a site</label><input id="s" role="combobox" value="Roots">"""
STATE = {"with_box": False}

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, body, code=200, headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items(): self.send_header(k, v)
        self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(body.encode())
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        signed_in = "s=1" in (self.headers.get("Cookie") or "")
        if u.path == "/signin": return self._send(SIGNIN)
        if u.path == "/eod-reports":
            if not signed_in: return self._send("", 302, {"Location": "/signin?redirect=/eod-reports"})
            return self._send(EOD % (BOX if STATE["with_box"] else ""))
        self._send("not found", 404)

def start(port):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s
