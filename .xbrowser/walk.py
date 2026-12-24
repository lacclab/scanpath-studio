"""Walk the running app in one real browser through WebDriver, step by step.

    python walk.py {safari,firefox,edge,chrome} URL OUT_DIR
"""
import json, os, pathlib, sys, time, traceback
from selenium import webdriver
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

name, URL, out = sys.argv[1], sys.argv[2].rstrip("/"), pathlib.Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
dl = pathlib.Path(os.environ.get("DL_DIR", str(pathlib.Path.home() / "Downloads"))); dl.mkdir(parents=True, exist_ok=True)

def make():
    if name == "safari":
        return webdriver.Safari()
    if name == "firefox":
        o = webdriver.FirefoxOptions(); o.add_argument("-headless")
        if os.environ.get("FF_BIN"): o.binary_location = os.environ["FF_BIN"]
        o.set_preference("browser.download.folderList", 2); o.set_preference("browser.download.dir", str(dl))
        from selenium.webdriver.firefox.service import Service
        return webdriver.Firefox(options=o, service=Service(os.environ["GECKO"]) if os.environ.get("GECKO") else None)
    o = webdriver.EdgeOptions() if name == "edge" else webdriver.ChromeOptions()
    for a in ("--headless=new", "--no-sandbox"): o.add_argument(a)
    if os.environ.get("CR_BIN"): o.binary_location = os.environ["CR_BIN"]
    o.add_experimental_option("prefs", {"download.default_directory": str(dl)})
    kw = {}
    if os.environ.get("CR_DRIVER"):
        from selenium.webdriver.edge.service import Service as ES
        from selenium.webdriver.chrome.service import Service as CS
        kw["service"] = (ES if name == "edge" else CS)(os.environ["CR_DRIVER"])
    return (webdriver.Edge if name == "edge" else webdriver.Chrome)(options=o, **kw)

d = make()
d.set_window_size(1440, 1000)
results = []
js = d.execute_script

def until(fn, t=40, what=""):
    end = time.time() + t; last = None
    while time.time() < end:
        try:
            last = fn()
            if last: return last
        except Exception as e: last = e
        time.sleep(0.2)
    raise AssertionError(f"timed out: {what} (last: {last!r:.200})")

def settle(quiet=1.2):
    until(lambda: js("return !!document.querySelector('[data-testid=\"stApp\"]')"), 90, "app")
    end = time.time() + 120; since = None
    while time.time() < end:
        busy = js("return !!document.querySelector('[data-testid=\"stStatusWidget\"]') || (document.querySelector('[data-testid=\"stApp\"]')||{dataset:{}}).dataset.testScriptState==='running'")
        if busy: since = None
        else:
            since = since or time.time()
            if time.time() - since > quiet: return
        time.sleep(0.15)
    raise AssertionError("never settled")

DEEP = """const deep=(css,root=document)=>{let o=[...root.querySelectorAll(css)];for(const e of root.querySelectorAll('*'))if(e.shadowRoot)o=o.concat(deep(css,e.shadowRoot));return o};"""

def visible(css, text=None, exact=False):
    return js(DEEP + """const [css,text,exact]=arguments;
      return deep(css).filter(e=>{const r=e.getBoundingClientRect();if(!r.width||!r.height)return false;
        if(getComputedStyle(e).visibility==='hidden')return false;
        const t=(e.innerText||'').trim(), a=e.getAttribute('aria-label')||''; return text==null||(exact?(t===text||a===text):(t.includes(text)||a.includes(text)));})""", css, text, exact)

def click(css, text=None, exact=False):
    e = until(lambda: visible(css, text, exact), 25, f"{css} {text}")[0]
    js("arguments[0].scrollIntoView({block:'center'})", e); time.sleep(0.25)
    try: e.click()
    except Exception: ActionChains(d).move_to_element(e).click().perform()
    return e

def frame(key="single"):
    d.switch_to.default_content()
    def look():
        for f in js("return [...document.querySelectorAll('iframe')]"):
            d.switch_to.default_content(); d.switch_to.frame(f)
            if js("const p=document.getElementById(arguments[0]);return !!(p&&p._fullLayout&&p.querySelector('.main-svg'))", f"truescale-{key}"): return f
        d.switch_to.default_content()
    return until(look, 60, f"plot {key}")

def shot(n):
    d.switch_to.default_content(); d.save_screenshot(str(out / f"{name}-{n}.png"))

def clean():
    d.switch_to.default_content()
    bad = js("return [...document.querySelectorAll('[data-testid=\"stException\"]')].map(e=>e.innerText.slice(0,300))")
    assert not bad, bad
    over = js("const m=document.querySelector('[data-testid=\"stMain\"]');return m.scrollWidth-m.clientWidth")
    assert over <= 1, f"page is {over}px wider than the window"

def at(el, act="move"):
    x, y = js("const r=arguments[0].getBoundingClientRect();const f=arguments[1]&&window.frameElement?window.frameElement.getBoundingClientRect():{x:0,y:0};return [Math.round(f.x+r.x+r.width/2),Math.round(f.y+r.y+r.height/2)]", el, name == "safari")
    a = ActionChains(d); a.w3c_actions.pointer_action.move_to_location(x, y)
    if act == "click": a.w3c_actions.pointer_action.click()
    if act == "menu": a.w3c_actions.pointer_action.context_click()
    if act == "move": a.w3c_actions.pointer_action.move_to_location(x + 1, y + 1)
    a.perform()

def step(title):
    def deco(fn):
        if os.environ.get('ONLY') and not any(o in title for o in os.environ['ONLY'].split('|')): return fn
        try:
            d.switch_to.default_content(); note = fn() or ""
            clean(); results.append((title, "ok", str(note)))
        except Exception as e:
            results.append((title, "FAIL", f"{type(e).__name__}: {e}"[:900]))
            try: shot("FAIL-" + title.split(":")[0].replace(" ", "-").replace("/", "-"))
            except Exception: pass
        print(*results[-1], sep=" | ", flush=True)
        return fn
    return deco

def goto(path):
    d.get(URL + path); settle()
    for b in visible(".st-key-sample_invitation_dismiss button"): b.click(); settle(); break

TRACES = "const p=document.getElementById('truescale-%s');return p._fullData.map(t=>[t.type,t.name||'',(t.x||[]).length])"

@step("Open Full: the figure draws")
def _():
    goto("/?ui=full&animate=0&source=demo"); frame()
    t = js(TRACES % "single"); b = js("return [innerWidth,innerHeight]"); shot("1-scanpath"); assert len(t) > 1; return f"{len(t)} traces, frame {b}"

@step("Fonts: the app's own typeface loads")
def _():
    return js("return [...document.fonts].filter(f=>f.status==='loaded').map(f=>f.family).filter((x,i,a)=>a.indexOf(x)===i).join(', ')")

@step("Heatmap preset")
def _():
    click(".st-key-viz_view_heatmap button"); settle(); frame()
    t = js(TRACES % "single"); shot("2-heatmap"); return [x[1] for x in t][:4]

@step("Back to Scanpath, next trial")
def _():
    click(".st-key-viz_view_scanpath button"); settle(); frame()
    a = js("return JSON.stringify(document.getElementById('truescale-single')._fullData.map(t=>Array.from(t.x||[]).slice(0,9)))")
    d.switch_to.default_content(); click(".st-key-single_next_trial button"); settle(); frame()
    b = js("return JSON.stringify(document.getElementById('truescale-single')._fullData.map(t=>Array.from(t.x||[]).slice(0,9)))"); assert a != b

@step("Keyboard: right arrow steps the trial")
def _():
    get = lambda: js("return (document.querySelector('.st-key-single_trial_id')||{}).innerText + [...document.querySelectorAll('.st-key-single_trial_id input')].map(i=>i.value)")
    a = get(); js("document.activeElement&&document.activeElement.blur()")
    ActionChains(d).send_keys(Keys.ARROW_RIGHT).perform(); settle(); b = get(); assert a != b, a

@step("Trial picker: open the list and pick")
def _():
    click(".st-key-single_trial_id input"); until(lambda: visible('[role="option"]'), 10, "options")
    o = visible('[role="option"]'); n = len(o); shot("3-picker"); o[min(1, n - 1)].click(); settle(); frame(); return f"{n} options"

@step("Hover a fixation: the tooltip shows")
def _():
    frame(); e = until(lambda: js("return [...document.querySelectorAll('.scatterlayer .points path')].filter(p=>{const r=p.getBoundingClientRect();return r.width>4&&r.top>0&&r.bottom<innerHeight&&r.right<innerWidth})"), 10, "markers")
    d.switch_to.default_content(); js("document.querySelector('[data-testid=\"stMain\"]').scrollTop=0"); frame()
    at(e[len(e)//2])
    return until(lambda: js("const h=document.querySelector('.hoverlayer .hovertext');return h&&h.textContent.slice(0,80)"), 8, "hovertext")

@step("Click a fixation: the data panel selects its row")
def _():
    goto("/?ui=full&source=synthetic&animate=0&data_panel=fixations"); until(lambda: visible(".st-key-data_panel_grid"), 20, "panel"); frame()
    until(lambda: js("return !!document.querySelector('g.sps-data-link')"), 15, "table link")
    e = js("return [...document.querySelectorAll('.scatterlayer .points path')].filter(p=>{const r=p.getBoundingClientRect();return r.width>4&&r.top>0&&r.bottom<innerHeight})")
    at(e[6], "click"); d.switch_to.default_content(); time.sleep(1); settle()
    r = until(lambda: js("const m=document.body.innerText.match(/Fixation 7 · onset/);return m&&m[0]"), 15, "selected row"); shot("4-data-panel"); return r

@step("Right-click a fixation: the menu opens")
def _():
    frame(); e = js("return [...document.querySelectorAll('.scatterlayer .points path')].filter(p=>{const r=p.getBoundingClientRect();return r.width>4&&r.top>0&&r.bottom<innerHeight})")
    at(e[len(e)//3], "menu"); d.switch_to.default_content()
    m = until(lambda: visible('[role="menu"]'), 10, "menu")[0]; items = [x.text for x in m.find_elements(By.CSS_SELECTOR, '[role^="menuitem"]')]; shot("5-menu")
    ActionChains(d).send_keys(Keys.ESCAPE).perform(); until(lambda: not visible('[role="menu"]'), 8, "menu closes"); return f"{len(items)} items"

@step("Undo with the keyboard")
def _():
    click(".st-key-viz_palette_print_grayscale button"); settle(); frame(); d.switch_to.default_content()
    was = js("return document.querySelector('.st-key-viz_undo button').disabled"); click(".st-key-viz_undo button"); settle(); assert not was

@step("Layer menu: open Fixations settings")
def _():
    b = until(lambda: visible('.st-key-plot_editor_tabs button[data-testid="stPopoverButton"]'), 10, "layer menus"); js("arguments[0].scrollIntoView({block:'center'})", b[0]); time.sleep(.3); b[0].click()
    p = until(lambda: visible('[data-testid="stPopoverBody"]'), 10, "popover")[0]; time.sleep(.5); r = js("const r=arguments[0].getBoundingClientRect();return [r.left,r.top,r.right,r.bottom,innerWidth,innerHeight].map(Math.round)", p); shot("6-layer-menu")
    ActionChains(d).send_keys(Keys.ESCAPE).perform(); time.sleep(.5); settle(); assert r[0] >= 0 and r[2] <= r[4] + 1, r; return r

@step("Compare: two scanpaths")
def _():
    click(".st-key-single_compare_toggle label"); settle(); frame("compare"); n = len(js(TRACES % "compare")); shot("7-compare")
    d.switch_to.default_content(); click(".st-key-single_compare_toggle label"); settle(); frame(); return f"{n} traces"

@step("Animation: play moves the replay, slider seeks")
def _():
    click(".st-key-viz_view_animation button"); settle(); d.switch_to.default_content()
    def rep():
        for f in js("return [...document.querySelectorAll('iframe')]"):
            d.switch_to.default_content(); d.switch_to.frame(f)
            if js("return !!document.querySelector('input[type=range]')&&!!document.querySelector('.main-svg')"): return True
    until(rep, 60, "replay"); val = lambda: js("return +document.querySelector('input[type=range]').value")
    labels = js("return [...document.querySelectorAll('button')].map(b=>(b.getAttribute('aria-label')||b.innerText).trim())")
    shot("8-replay"); until(rep)
    v0 = val(); playing = js("return [...document.querySelectorAll('button')].some(b=>/pause/i.test((b.getAttribute('aria-label')||b.title||'')+b.innerText))")
    time.sleep(1.5)
    if val() == v0:
        [x for x in d.find_elements(By.TAG_NAME, "button") if "Play" in ((x.get_attribute("aria-label") or "") + x.text)][0].click()
    time.sleep(3); v1 = val(); assert v1 != v0, (v0, v1, labels[:8])
    js("const s=document.querySelector('input[type=range]');s.value=s.max;s.dispatchEvent(new Event('input',{bubbles:true}));s.dispatchEvent(new Event('change',{bubbles:true}))"); time.sleep(.6)
    return f"{v0} → {v1}; {labels[:6]}"

@step("Export: download the figure as HTML")
def _():
    click(".st-key-viz_view_scanpath button"); settle(); frame(); d.switch_to.default_content()
    before = set(dl.iterdir()); click('[role="tab"]', "Export"); settle(); click('[data-testid="stButtonGroup"] button', "HTML", True); settle(); shot("9-export")
    click(".stDownloadButton button", "Download HTML"); 
    f = until(lambda: [x for x in set(dl.iterdir()) - before if x.suffix == ".html"], 25, f"file in {dl}")[0]; return f"{f.name}, {f.stat().st_size} bytes"

@step("Export: download PNG")
def _():
    before = set(dl.iterdir()); click('[data-testid="stButtonGroup"] button', "PNG", True); settle(); until(lambda: visible("button", "Download PNG"), 90, "PNG ready"); click("button", "Download PNG")
    f = until(lambda: [x for x in set(dl.iterdir()) - before if x.suffix == ".png"], 45, f"file in {dl}")[0]; return f"{f.stat().st_size} bytes"

@step("Share: copy the link")
def _():
    click('[role="tab"]', "Share"); settle(); f = until(lambda: visible('iframe[title="Shareable link with a copy button"]'), 15, "share frame")[0]
    js("arguments[0].scrollIntoView({block:'center'})", f); d.switch_to.frame(f); d.find_element(By.ID, "sps-share-action").click()
    s = until(lambda: js("return document.getElementById('sps-share-status').textContent"), 5, "status"); shot("10-share"); assert "copied" in s, s; return s

@step("Share → Settings file: preview and copy button")
def _():
    click('[data-testid="stButtonGroup"] button', "Settings file"); settle()
    code = until(lambda: visible('[data-testid="stCode"]'), 15, "code box")[0]; js("arguments[0].scrollIntoView({block:'center'})", code)
    size = js("const c=arguments[0];const s=[c,...c.querySelectorAll('*')].find(e=>e.scrollHeight>e.clientHeight+20&&/auto|scroll/.test(getComputedStyle(e).overflowY));return [Math.round(c.getBoundingClientRect().height),s?s.scrollHeight:0]", code)
    text = js("return arguments[0].querySelector('code').innerText", code); json.loads(text)
    js("window.__copied=null;const c=navigator.clipboard;if(c){const w=c.writeText.bind(c);c.writeText=async t=>{try{const r=await w(t);window.__copied=['ok',t];return r}catch(e){window.__copied=['fail '+e,t];throw e}}};document.addEventListener('copy',()=>{window.__copied=window.__copied||['copy event',String(getSelection())]})")
    ActionChains(d).move_to_element(code).perform(); time.sleep(.5)
    b = until(lambda: js("return [...arguments[0].parentElement.querySelectorAll('button')].concat([...arguments[0].querySelectorAll('button')])", code), 5, "copy button")[0]; shot("11-settings"); b.click()
    c = until(lambda: js("return window.__copied"), 5, "copied"); assert not c[0].startswith("fail"), c[0]; json.loads(c[1]); assert size[1] > size[0], size; return f"box {size[0]}px over {size[1]}px, {c[0]}, {len(c[1])} chars"

@step("Prepare figure for export: the workspace draws")
def _():
    goto("/?ui=full&prepare=1&source=demo"); f = until(lambda: visible('iframe[title="Publication figure workspace"]'), 40, "workspace")[0]
    d.switch_to.frame(f); until(lambda: js("return !!document.querySelector('#sheet > svg')"), 30, "sheet"); d.switch_to.default_content(); js("arguments[0].scrollIntoView({block:'center'})", f); shot("12-prepare")
    d.switch_to.frame(f); before = set(dl.iterdir()); [b for b in d.find_elements(By.TAG_NAME, "button") if "Download PNG" in (b.text + (b.get_attribute("aria-label") or ""))][0].click()
    x = until(lambda: [x for x in set(dl.iterdir()) - before if x.suffix == ".png"], 30, "png")[0]; return f"{x.stat().st_size} bytes"

@step("DEBUG workspace files")
def _():
    goto("/?ui=full&prepare=1&source=demo"); f = until(lambda: visible('iframe[title="Publication figure workspace"]'), 40, "workspace")[0]
    js("arguments[0].scrollIntoView({block:'center'})", f); time.sleep(1)
    d.switch_to.frame(f); until(lambda: js("return !!document.querySelector('#sheet > svg')"), 30, "sheet"); d.set_script_timeout(60); out = []
    for fmt in ("svg", "png", "tiff"):
        out.append(d.execute_async_script("const [f,done]=arguments;const t=performance.now();window.publicationBytes(f).then(b=>done([f,'ok',b.length,Math.round(performance.now()-t)]),e=>done([f,'error',e.name+': '+e.message]))", fmt))
    out.append(js("return [location.href.slice(0,40), window.origin, window.frameElement&&window.frameElement.getAttribute('sandbox')]"))
    js("window.__c=[];const o=HTMLAnchorElement.prototype.click;HTMLAnchorElement.prototype.click=function(){window.__c.push([this.download,this.href.slice(0,30),navigator.userActivation&&navigator.userActivation.isActive]);return o.call(this)}")
    for fmt in ("SVG", "PNG"):
        before = {(x.name, x.stat().st_mtime) for x in dl.iterdir()}
        B = "const t=arguments[0];return [...document.querySelectorAll('button')].filter(b=>[b.getAttribute('aria-label'),b.title,b.textContent.trim()].includes(t))[0]"
        b = js(B, f"File format: {fmt}") or js(B, fmt); b.click(); time.sleep(1.5)
        b = js(B, f"Download {fmt}")
        if not b: out.append([fmt, "no button", js("return [...document.querySelectorAll('button')].map(b=>b.getAttribute('aria-label')||b.textContent.trim())")]); continue
        b.click(); time.sleep(10)
        out.append([fmt, [x.name for x in dl.iterdir() if (x.name, x.stat().st_mtime) not in before], js("return window.__c.splice(0)"), js("return [...document.querySelectorAll('#message,[role=status],[role=alert]')].map(e=>e.innerText)")])
    shot("12b-debug"); return out

@step("Corpus Analysis: charts draw")
def _():
    goto("/corpus-analysis?source=demo&ui=full"); 
    def charts():
        d.switch_to.default_content(); n = len(js(DEEP+"return deep('.js-plotly-plot .main-svg')"))
        for f in js("return [...document.querySelectorAll('iframe')]"):
            d.switch_to.default_content(); d.switch_to.frame(f); n += js("return document.querySelectorAll('.js-plotly-plot').length")
        d.switch_to.default_content(); return n
    try: n = until(charts, 25, "charts")
    finally: shot("13-corpus")
    return f"{n} charts"

@step("Data Management: the tables draw")
def _():
    goto("/data?source=demo"); t = until(lambda: visible("*", "Raw gaze samples"), 30, "table"); shot("14-data")

@step("Draw a scanpath: click words, drag a marker")
def _():
    goto("/?source=author"); click("button", "Try a sentence"); until(lambda: js(DEEP+"return deep('.authoring-canvas .word-box').length>2"), 25, "words"); settle()
    q = lambda c: js(DEEP+"return deep('.authoring-canvas '+arguments[0]).length", c)
    for i in (0, 2):
        w = js(DEEP+"return deep('.authoring-canvas .word-box')[arguments[0]]", i); js("arguments[0].scrollIntoView({block:'center'})", w); ActionChains(d).move_to_element(w).click().perform(); settle()
    until(lambda: q(".fixation") == 2, 10, "2 fixations"); click("button", "Select & move"); m = js(DEEP+"return deep('.authoring-canvas .fixation')[0]"); y = m.get_attribute("cy")
    ActionChains(d, duration=40).move_to_element(m).click_and_hold().move_by_offset(0, 10).move_by_offset(0, 30).release().perform(); settle()
    y2 = js(DEEP+"return Math.max(...deep('.authoring-canvas .fixation').map(e=>+e.getAttribute('cy')))"); shot("15-draw"); sel = js(DEEP+"const c=deep('.authoring-canvas .word-label')[0];const g=getComputedStyle(c);return [String(getSelection()).slice(0,60), g.webkitUserSelect, g.userSelect]"); print("SELECTION", sel); assert float(y2) > float(y), (y, y2); return f"y {y} → {y2}"

@step("Draft download right after an edit")
def _():
    b = visible("button", "Download draft (JSON)")[0]; w = js(DEEP+"return deep('.authoring-canvas .word-box')[1]"); click("button", "Draw", True); js("arguments[0].scrollIntoView({block:'center'})", w); time.sleep(.5)
    before = {(x.name, x.stat().st_mtime) for x in dl.iterdir()}
    ActionChains(d, duration=20).move_to_element(w).click().move_to_element(b).click().perform()
    f = until(lambda: [x for x in dl.iterdir() if x.suffix == ".json" and (x.name, x.stat().st_mtime) not in before], 20, "draft")[0]; time.sleep(1)
    return f"{f.name}: {len(json.loads(f.read_text())['fixations'])} fixations"

@step("Import: upload a CSV")
def _():
    goto("/data?source=demo"); click(".st-key-add_dataset_menu button, button", "Add dataset"); time.sleep(1); settle(); shot("16-import-open")
    b = visible("button", "Import files"); 
    if b: b[0].click(); settle()
    fx = out / "fixations.csv"; fx.write_text("participant_id,trial_id,x,y,duration\n" + "".join(f"p1,t1,{100+i*60},200,{200+i}\n" for i in range(9)))
    i = until(lambda: js("return [...document.querySelectorAll('input[type=file]')]"), 25, "file input"); i[0].send_keys(str(fx.resolve())); time.sleep(1); settle(); shot("17-import"); until(lambda: js("return document.body.innerText.includes('fixations.csv')"), 10, "file name")

@step("Dark mode")
def _():
    goto("/?ui=full&animate=0&source=demo&embed_options=dark_theme"); frame(); shot("18-dark")

@step("Phone width")
def _():
    d.set_window_size(500, 900); goto("/?animate=0&source=demo"); frame(); shot("19-narrow"); return js("return [innerWidth,document.documentElement.scrollWidth]")

@step("Repeat: Escape closes a layer menu")
def _():
    goto("/?ui=full&animate=0&source=demo"); frame(); d.switch_to.default_content(); res = []
    opened = lambda: bool(visible('[data-testid="stPopoverBody"]'))
    ACT = "const a=document.activeElement;return a.tagName+' '+(a.dataset.testid||a.className||'').toString().slice(0,40)"
    for i in range(24):
        b = visible('.st-key-plot_editor_tabs button[data-testid="stPopoverButton"]')[i % 3]
        js("arguments[0].scrollIntoView({block:'center'})", b); time.sleep(.3); b.click(); until(opened, 10, "opens"); time.sleep([.1, .5, 1.5][i // 3 % 3])
        focus = js(ACT); ActionChains(d).send_keys(Keys.ESCAPE).perform(); t = time.time(); how = "esc"
        while opened() and time.time() - t < 3: time.sleep(.05)
        took = round(time.time() - t, 2)
        if opened(): ActionChains(d).send_keys(Keys.ESCAPE).perform(); time.sleep(1); how = "2nd esc"
        if opened(): js("arguments[0].scrollIntoView({block:'center'})", visible('.st-key-viz_undo')[0]); d.find_element(By.TAG_NAME, "h1").click() if visible("h1") else b.click(); time.sleep(1); how = "click"
        if opened(): how = "STUCK"
        res.append((i, how, took, focus)); settle(.4)
    for r in res: print("ESC", *r, sep=" | ")
    return {h: sum(r[1] == h for r in res) for h in ("esc", "2nd esc", "click", "STUCK")}

@step("Repeat: Compare on and off")
def _():
    ns = []
    for i in range(5):
        d.switch_to.default_content(); click(".st-key-single_compare_toggle label"); settle(); frame("compare"); ns.append(len(js(TRACES % "compare")))
        d.switch_to.default_content(); click(".st-key-single_compare_toggle label"); settle(); frame()
    return ns

caps = d.capabilities; print("BROWSER", caps.get("browserName"), caps.get("browserVersion"), caps.get("platformName"))
(out / f"{name}.json").write_text(json.dumps({"browser": [caps.get("browserName"), caps.get("browserVersion"), str(caps.get("platformName"))], "results": results}, indent=1, ensure_ascii=False))
d.quit()
