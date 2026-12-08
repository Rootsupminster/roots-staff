"""Tiny stand-in for Yetipay Basecamp: sign-in form, then End of day reports
(with or without the "Choose a site" box)."""
import http.server, threading, urllib.parse

SIGNIN = """<html><body><main><h2>Sign In</h2>
<label for="e">Email</label><input id="e" type="text">
<label for="p">Password</label><input id="p" type="password">
<button id="b" disabled>Sign In</button></main><script>
const e=document.getElementById('e'),p=document.getElementById('p'),b=document.getElementById('b');
const upd=()=>{b.disabled=!(e.value&&p.value)}; e.oninput=upd; p.oninput=upd;
b.onclick=()=>{ if(p.value==='right'){document.cookie='s=1;path=/';location.href='/eod-reports'} };
</script></body></html>"""
EOD = """<html><body><main><h1>End of day reports</h1>%s
<div>07</div><div>DEC</div><div>2026</div><div>Roots</div>
<div>Start: 07 Dec 2026, 02:00</div><div>End: 08 Dec 2026, 02:00</div><div>Total</div><div>£1,111.11</div>
</main></body></html>"""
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
