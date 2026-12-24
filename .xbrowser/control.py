"""Does this machine's Safari draw at all? Canvas and screenshot of a trivial page, then the workspace."""
import base64, collections, http.server, io, threading, time
from selenium import webdriver
from PIL import Image

HTML = b"<!doctype html><body style='background:#fff'><h1 style='color:#000;font-size:80px'>Plain text</h1></body>"
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(HTML)
    def log_message(self, *a): pass
threading.Thread(target=http.server.HTTPServer(("127.0.0.1", 8799), H).serve_forever, daemon=True).start()
d = webdriver.Safari(); d.set_script_timeout(60); d.get("http://127.0.0.1:8799/"); time.sleep(2)
JS = """const [w,h,opt,svg,done]=arguments;(async()=>{const c=document.createElement('canvas');c.width=w;c.height=h;const x=c.getContext('2d',opt);x.fillStyle='red';x.fillRect(0,0,w,h);
if(svg){const i=new Image();i.src='data:image/svg+xml,'+encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><circle cx="50" cy="50" r="40"/></svg>`);await i.decode();x.drawImage(i,0,0,w,h)}
const b=await new Promise(o=>c.toBlob(o));let g;try{g=[...x.getImageData(0,0,1,1).data]}catch(e){g=e.name}return [b&&b.size,g]})().then(done,e=>done(String(e)))"""
for args in ((100, 100, {}, False), (100, 100, {"willReadFrequently": True}, False), (2000, 1100, {}, False), (2000, 1100, {"willReadFrequently": True}, False), (2000, 1100, {}, True), (2000, 1100, {"willReadFrequently": True}, True)):
    print("CONTROL canvas", args, d.execute_async_script(JS, *args), flush=True)
im = Image.open(io.BytesIO(d.get_screenshot_as_png())).convert("L"); print("CONTROL screenshot", im.size, "dark pixels", sum(v for k, v in enumerate(im.histogram()) if k < 100))
d.quit()
