"""PC-Control's tools on a browser tab through the client's extension. Needs the extension connected; skips otherwise. Opens one
background tab of its own (a local page) and closes it."""
import asyncio, http.server, os, threading

os.environ.setdefault("PC_CONTROL_MODE", "auto")
from pc_control import server, web

PAGE = b"""<!doctype html><meta charset=utf-8><title>pcc-web</title><label>Nombre <input id=n></label><input type=password aria-label=Clave>
<input role=combobox aria-label=Buscar id=q><label>Pais <select id=c><option>Espana</option><option>Francia</option></select></label>
<button onclick="o.textContent='hola '+n.value+'|'+q.value+'|'+c.value">Saludar</button><p id=o></p>"""


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(PAGE)

    def log_message(self, *a):
        pass


async def main():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    r = await server.open_app(f"http://127.0.0.1:{srv.server_address[1]}/", ctx=None)
    tab = r.split()[0].split("=")[1]
    try:
        assert tab.startswith("tab:") and "Saludar" in r, r
        await server.type(tab, "Nombre", "Ada ñ", ctx=None)
        await server.type(tab, "Buscar", "camiseta azul", replace=True, ctx=None)      # a search box (role=combobox) takes text
        await server.type(tab, "Pais", "Francia", ctx=None)                              # a real <select> picks the option
        await server.click(tab, "Saludar", ctx=None)
        assert "hola Ada ñ|camiseta azul|Francia" in await server.read(tab, ctx=None)
        secret_line = [line for line in (await server.look(tab, ctx=None)).splitlines() if "Clave" in line][0]
        assert "[secret]" in secret_line, secret_line
        secret = secret_line.split()[0]
        try:
            await server.type(tab, secret, "x", ctx=None); raise AssertionError("typed into a password field")
        except server.ToolError as e:
            assert "password" in str(e), e
        assert tab in await server.windows("pcc-web", ctx=None)
        print("PASS web")
    finally:
        web.call("tabs", {"action": "close", "tab": int(tab.split(":")[1])})
        srv.shutdown()


if not web.available():
    print("SKIP: the browser extension is not connected")
else:
    asyncio.run(main())
