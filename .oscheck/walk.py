"""Start one copy of Scanpath Studio and check five things in a real browser.

    python walk.py OUT_DIR CHANNEL COMMAND [ARG ...]

COMMAND starts the app (the desktop app's executable, or `scanpath-studio run`).
CHANNEL is a Playwright browser channel (chrome, msedge), or "bundled".
Every step prints `RESULT | step | ok/FAIL | what was seen`.
"""
import json, os, pathlib, platform, re, socket, struct, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright

out = pathlib.Path(sys.argv[1]).resolve(); channel = sys.argv[2]; command = sys.argv[3:]
out.mkdir(parents=True, exist_ok=True)
results, url = [], None
WAIT = float(os.environ.get("WAIT_S", "60"))


def system():
    if sys.platform == "darwin":
        name = subprocess.run(["sw_vers"], capture_output=True, text=True).stdout.split("\n")
        return " ".join(x.split(":")[-1].strip() for x in name if x) + " " + platform.machine()
    if sys.platform == "win32":
        ps = "$o=Get-CimInstance Win32_OperatingSystem; \"$($o.Caption) $($o.Version) $($o.OSArchitecture)\""
        return subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.strip()
    text = pathlib.Path("/etc/os-release").read_text()
    return re.search('PRETTY_NAME="(.*)"', text)[1] + " " + platform.machine()


def step(title):
    def run(fn):
        start = time.time()
        try:
            note, state = fn(), "ok"
            bad = page.locator('[data-testid="stException"]').all_inner_texts() if page else []
            assert not bad, bad
        except Exception as exc:
            note, state = f"{type(exc).__name__}: {str(exc)[:700]}", "FAIL"
        if page:
            try: page.screenshot(path=str(out / f"{len(results) + 1}-{re.sub('[^a-z]+', '-', title.lower())}.jpg"), type="jpeg", quality=70)
            except Exception: pass
        results.append((title, state, str(note)))
        print("RESULT", title, state, f"{time.time() - start:.1f}s", note, sep=" | ", flush=True)
        if state == "FAIL" and title.startswith(("Launch", "Load")): raise SystemExit("cannot go on")
        return fn
    return run


def settle(quiet=1200, limit=150):
    page.locator('[data-testid="stApp"]').wait_for(timeout=limit * 1000)
    busy = page.locator('[data-testid="stStatusWidget"]'); end = time.time() + limit
    while time.time() < end:
        if not busy.count():
            page.wait_for_timeout(quiet)
            if not busy.count(): return
        page.wait_for_timeout(200)
    raise AssertionError("the app never stopped running")


def plot():
    """The frame holding the drawn figure."""
    end = time.time() + WAIT
    while time.time() < end:
        for frame in page.frames[1:]:
            try:
                if frame.locator("#truescale-single .main-svg").count(): return frame
            except Exception: pass
        page.wait_for_timeout(300)
    raise AssertionError("no figure was drawn")


def fixations():
    """x of every fixation marker in the drawn figure, and the markers on screen."""
    return plot().evaluate("""() => { const p = document.getElementById('truescale-single');
        return [p._fullData.filter(t => (t.mode || '').includes('markers') && t.x).map(t => Array.from(t.x)),
                p.querySelectorAll('.scatterlayer .points path').length, p._fullData.map(t => t.type)]; }""")


WORDS = "The old clock in the hall stopped at noon".split()
def tables():
    fix, words = "participant_id,trial_id,x,y,duration\n", "participant_id,trial_id,word_id,word,x,y,width,height,first_fixation_duration\n"
    for t in (1, 2, 3):
        for n, p in enumerate(("p1", "p2")):
            words += "".join(f"{p},t{t},{i + 1},{w},{100 + i * 110},200,100,50,{200 + 10 * i + t + n}\n" for i, w in enumerate(WORDS))
            fix += "".join(f"{p},t{t},{150 + 9 * n + (i * (t + 1)) % 9 * 110},{220 + t},{180 + 10 * i + t}\n" for i in range(9))
    (out / "fixations.csv").write_text(fix); (out / "words.csv").write_text(words)


page = None
print("SYSTEM |", system(), "| Python", platform.python_version(), platform.machine(), flush=True)
print("COMMAND |", " ".join(command), flush=True)
with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
home = tempfile.mkdtemp(prefix="sps-check-")
env = {**os.environ, "SCANPATH_STUDIO_STATE_DIR": home + "/state", "SCANPATH_STUDIO_DATA_HOME": home + "/data",
       "SCANPATH_STUDIO_DOWNLOAD_DIR": home + "/downloads", "SCANPATH_DESKTOP_PORT": str(port), "SCANPATH_DESKTOP_NO_BROWSER": "1",
       "SCANPATH_DESKTOP_NO_LOG_FILE": "1", "SCANPATH_DESKTOP_IDLE_EXIT_S": "0", "PYTHONUTF8": "1"}
if command[-1] == "run": command += ["--server.port", str(port), "--server.address", "127.0.0.1", "--server.headless", "true", "--browser.gatherUsageStats", "false"]
log = open(out / "app.log", "w+", encoding="utf-8", errors="replace")
app = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT, cwd=home)
url = f"http://127.0.0.1:{port}"

try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**({} if channel == "bundled" else {"channel": channel}))

        @step("Launch")
        def _():
            global page
            start = time.time()
            while True:
                assert app.poll() is None, f"the app exited with {app.returncode}"
                assert time.time() - start < 300, "no answer in 300 s"
                try:
                    if urllib.request.urlopen(url + "/_stcore/health", timeout=2).read(2) == b"ok": break
                except OSError: time.sleep(0.3)
            up = time.time() - start
            page = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True).new_page()
            page.set_default_timeout(WAIT * 1000); page.goto(url); settle()
            page.get_by_role("button", name="Import files", exact=True).first.wait_for()
            return f"server up after {up:.1f}s; first page drawn in {browser.browser_type.name} {browser.version}"

        @step("Load data: import two CSV files")
        def _():
            tables()
            page.get_by_role("button", name="Import files", exact=True).first.click(); settle()
            for key, name in (("fix", "fixations"), ("words", "words")):
                page.locator(f".st-key-col_map_{key}_upload input[type=file]").set_input_files(str(out / f"{name}.csv")); settle()
            page.get_by_role("button", name="Add dataset", exact=True).click(); settle()
            page.get_by_test_id("stDialog").get_by_role("button", name="Open in Scanpath View").first.click(); settle()
            page.locator(".st-key-viz_view_scanpath button").first.click(); settle()
            xs, marks, _ = fixations()
            assert [150 + i * 2 % 9 * 110 for i in range(9)] in xs, xs
            labels = plot().evaluate("() => document.getElementById('truescale-single').textContent")
            assert "clock" in labels, labels[:200]
            return f"{marks} marks on screen; the 9 fixations have the file's x values; the text is drawn"

        @step("Move between trials")
        def _():
            seen = [fixations()[0]]
            for _ in range(2):
                page.locator(".st-key-single_next_trial button").first.click(); settle(); seen.append(fixations()[0])
            page.locator(".st-key-single_prev_trial button").first.click(); settle(); back = fixations()[0]
            assert seen[0] != seen[1] != seen[2] and seen[0] != seen[2] and back == seen[1], seen
            return "next, next, previous: three different trials, and back to the second"

        @step("Visualization: Scanpath")
        def _():
            _, marks, kinds = fixations(); assert marks >= 9; return f"{marks} marks, {len(kinds)} traces"

        @step("Visualization: Heatmap")
        def _():
            page.locator(".st-key-viz_view_heatmap button").first.click(); settle()
            kinds = fixations()[2]; drawn = plot().evaluate("() => document.querySelectorAll('#truescale-single .heatmaplayer image, #truescale-single .contourlayer path, #truescale-single .shapelayer path, #truescale-single .imagelayer image').length")
            assert drawn, kinds; return f"{drawn} heatmap elements; traces {sorted(set(kinds))}"

        @step("Visualization: Animation plays")
        def _():
            page.locator(".st-key-viz_view_animation button").first.click(); settle(); end = time.time() + WAIT; f = None
            while not f and time.time() < end:
                f = next((x for x in page.frames[1:] if x.locator("input[type=range]").count() and x.locator(".main-svg").count()), None); page.wait_for_timeout(300)
            assert f, "no replay"
            slider = f.locator("input[type=range]").first; a = slider.input_value(); vals = {a}
            play = f.get_by_role("button", name=re.compile("Play")).first
            if play.count() and play.is_visible(): play.click()
            for _ in range(20): page.wait_for_timeout(250); vals.add(slider.input_value())
            assert len(vals) > 2, vals; return f"the replay moved through {len(vals)} positions"

        @step("Visualization: Corpus Analysis")
        def _():
            page.locator('a').filter(has_text="Corpus Analysis").first.click(); settle(); page.wait_for_timeout(2000)
            n = sum(f.locator(".js-plotly-plot .main-svg").count() for f in page.frames); assert n, "no chart"
            return f"{n} chart layers"

        def save(fmt, check):
            page.locator('[data-testid="stButtonGroup"]').get_by_text(fmt, exact=True).first.click(); settle()
            whole = page.get_by_role("checkbox", name=re.compile("Self-contained HTML")).first
            if fmt == "HTML" and whole.count() and not whole.is_checked(): whole.click(force=True); settle()
            button = page.get_by_role("button", name=re.compile(f"Download {fmt}")).first; button.wait_for(timeout=2 * WAIT * 1000)
            with page.expect_download(timeout=2 * WAIT * 1000) as got: button.click()
            path = out / got.value.suggested_filename; got.value.save_as(path); data = path.read_bytes()
            return f"{path.name}, {len(data):,} bytes, {check(data)}"

        def png(data):
            assert data[:8] == b"\x89PNG\r\n\x1a\n"; from PIL import Image; import io
            im = Image.open(io.BytesIO(data)).convert("RGB"); colors = len(im.getcolors(1 << 24)); assert colors > 50, colors
            return f"{im.width}x{im.height} px, {colors} colors"
        def svg(data):
            text = data.decode(); assert "<svg" in text and "clock" in text; return f"{text.count('<path')} paths, text included"
        def html(data):
            text = data.decode(); assert "Plotly" in text or "plotly" in text
            tab = page.context.new_page(); tab.goto((out / next(p.name for p in out.glob("*.html"))).as_uri()); tab.locator(".main-svg").first.wait_for(timeout=60000)
            n = tab.locator(".scatterlayer .points path").count(); tab.close(); assert n >= 9, n; return f"reopened: {n} marks"
        def pdf(data):
            assert data[:5] == b"%PDF-" and b"%%EOF" in data[-64:]; return "a complete PDF"

        @step("Export: open the Export tab")
        def _():
            page.locator('a').filter(has_text="Scanpath View").first.click(); settle()
            page.locator(".st-key-viz_view_scanpath button").first.click(); settle(); plot()
            page.get_by_role("tab", name=re.compile("Export")).click(); settle()
            return "formats: " + ", ".join(t.replace("\n", " ") for t in page.locator('[data-testid="stTabPanel"]:visible [data-testid="stButtonGroup"] button').all_inner_texts())

        for fmt, check in (("HTML", html), ("PNG", png), ("SVG", svg), ("PDF", pdf)):
            step(f"Export: {fmt}")(lambda: save(fmt, check))

        @step("Export: bundle of every trial's figure")
        def _():
            import io, zipfile
            page.locator(".st-key-ui_mode_switch").get_by_text("Full", exact=True).click(); settle()
            page.get_by_text("Export bundle", exact=True).first.click(); settle()
            page.get_by_role("button", name=re.compile("Build")).first.click(); settle(limit=300)
            button = page.get_by_text(re.compile("Download bundle")).first; button.wait_for(timeout=2 * WAIT * 1000)
            with page.expect_download(timeout=2 * WAIT * 1000) as got: button.click()
            path = out / "bundle.zip"; got.value.save_as(path); z = zipfile.ZipFile(path); assert z.testzip() is None
            figs = [n for n in z.namelist() if n.endswith((".png", ".svg", ".pdf", ".html"))]; print("BUNDLE", z.namelist())
            assert len(figs) >= 6, figs; return f"{len(figs)} figures for 6 trials: {figs[0]} ..."

        if os.environ.get("OWN_WINDOW"):
            @step("Desktop app opens its own window")
            def _():
                global app
                app.kill(); app.wait()
                own = {k: v for k, v in env.items() if k != "SCANPATH_DESKTOP_NO_BROWSER"}
                app = subprocess.Popen(command, env=own, stdout=log, stderr=subprocess.STDOUT, cwd=home); end = time.time() + 180
                listing = ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | % CommandLine"] if sys.platform == "win32" else ["ps", "-axww", "-o", "args"]
                while time.time() < end:
                    lines = [x.strip() for x in subprocess.run(listing, capture_output=True, text=True, errors="replace").stdout.splitlines() if f"--app={url}" in x]
                    if lines: return lines[0][:160]
                    time.sleep(1)
                raise AssertionError("no app window in 180 s")
        browser.close()
finally:
    app.kill()
    log.flush(); log.seek(0); print("APP LOG (end) |", log.read()[-2500:])
if os.environ.get("SHOTS"):
    import base64, io; from PIL import Image
    for f in sorted(out.glob("*.jpg")):
        im = Image.open(f); im.thumbnail((720, 720)); b = io.BytesIO(); im.save(b, "JPEG", quality=55)
        print("SHOT", f.name, base64.b64encode(b.getvalue()).decode(), sep=" | ", flush=True)
bad = [r for r in results if r[1] != "ok"]
(out / "results.json").write_text(json.dumps({"system": system(), "command": sys.argv[3:], "results": results}, indent=1))
print(f"SUMMARY | {len(results) - len(bad)} of {len(results)} ok"); sys.exit(bool(bad))
