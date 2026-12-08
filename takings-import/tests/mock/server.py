"""Tiny stand-in for GoEpos Web Office, used only to test the browser steps:
sign-in, the report form (styled tick boxes, confirm box), the report opening
in a new tab, and figures filled in by JavaScript."""
import http.server, json, sys, threading, urllib.parse

LOGIN = """<html><body><form id="gep_login" method="post" action="/en/login">
<input name="email"><input name="password" type="password"><button type="submit">Log in</button></form></body></html>"""
FILTER = """<html><body><form id="report_setup_frm" target="_blank" action="/en/account/reporting/reports_financial">
<input id="from_date" name="from_date">
<input type="checkbox" id="as_start_date" name="as_start_date" style="display:none"><label for="as_start_date">Above Date Is The Start Of The Week</label>
<input type="checkbox" class="chkLocation" id="saleslocation0" name="loc0" style="display:none"><label for="saleslocation0">Roots</label>
<button type="button" id="run_report">Run Report</button></form>
<div class="ui-dialog" style="display:none"><button type="button" id="view">View Report</button></div>
<script>
document.getElementById('run_report').onclick=()=>{document.querySelector('.ui-dialog').style.display='block'};
document.getElementById('view').onclick=()=>{document.getElementById('report_setup_frm').submit()};
</script></body></html>"""
REPORT = """<html><body><div id="r">Loading</div><script>
setTimeout(()=>{document.getElementById('r').innerHTML=`<table>
<tr><td></td><td>%(d1)s</td><td></td><td>%(d2)s</td><td></td><td>WEEKLY TOTAL</td><td></td></tr>
<tr><td>Net Sales (Orders Paid For)</td><td>3</td><td>£300.00</td><td>2</td><td>£150.50</td><td>5</td><td>£450.50</td></tr>
<tr><td>In Drawer Totals</td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
<tr><td>Cash</td><td>1</td><td>£50.00</td><td>1</td><td>£20.50</td><td>2</td><td>£70.50</td></tr>
<tr><td>Credit Card</td><td>2</td><td>£250.00</td><td>1</td><td>£130.00</td><td>3</td><td>£380.00</td></tr></table>`},800);
</script></body></html>"""
STATE = {"bad_login": False, "seen": {}}

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, body, code=200, headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items(): self.send_header(k, v)
        self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(body.encode())
    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query)
        if u.path == "/en/login": return self._send(LOGIN)
        if u.path == "/en/account/": return self._send("<html><body>Home</body></html>")
        if u.path.endswith("/filters/wk_fi_sa"): return self._send(FILTER)
        if u.path.endswith("/reports_financial"):
            STATE["seen"] = {k: v[0] for k, v in q.items()}
            import datetime as dt
            d1 = dt.datetime.strptime(q["from_date"][0], "%d-%m-%Y").date()
            d2 = d1 + dt.timedelta(days=1)
            return self._send(REPORT % {"d1": d1.strftime("%d-%m-%Y"), "d2": d2.strftime("%d-%m-%Y")})
        if u.path == "/state": return self._send(json.dumps(STATE))
        self._send("not found", 404)
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); body = urllib.parse.parse_qs(self.rfile.read(n).decode())
        if body.get("password", [""])[0] == "right":
            return self._send("", 302, {"Location": "/en/account/"})
        return self._send(LOGIN)

def start(port):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s
