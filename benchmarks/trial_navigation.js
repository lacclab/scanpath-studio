// Run in a Playwright CLI session that has opened a local Scanpath Studio URL.
// Use a saved dataset or ?source=demo&ui=full&v=2 with two adjacent, distinct
// static plots and Next enabled. Keep the tab in front. Run from the repo root
// with playwright-cli run-code --filename=benchmarks/trial_navigation.js.
// Reload twice. Each pass discards one warm-up pair, then samples twenty Next
// clicks with a Previous click between them. No reading data leaves the page.
async page => {
  const url = new URL(page.url());
  if (!["127.0.0.1", "localhost", "[::1]"].includes(url.hostname)) {
    throw new Error("Use a local preview with a test dataset.");
  }
  const targets = [];
  const sessions = [];
  await page.setViewportSize({width: 1350, height: 920});
  for (let pass = 0; pass < 2; pass++) {
    await page.goto(url.href);
    await page.waitForFunction(() => Array.from(document.querySelectorAll("iframe"))
      .some(f => f.contentDocument?.querySelector("#truescale-single .main-svg")));
    await page.waitForTimeout(550);
    const stats = await page.evaluate(async expected => {
      const button = direction =>
        document.querySelector(".st-key-single_" + direction + "_trial button");
      const label = () => document.querySelector(".st-key-single_trial_id input")?.value;
      const paint = () => new Promise(resolve => requestAnimationFrame(resolve));
      function snapshot() {
        const graph = Array.from(document.querySelectorAll("iframe"))
          .map(f => f.contentDocument?.querySelector("#truescale-single")).find(Boolean);
        const trace = graph?._fullData?.find(t => t.name === "Fixations");
        if (!trace || !label() || !graph.querySelector(".main-svg") ||
            document.documentElement.hasAttribute("data-sps-trial-loading") ||
            document.querySelector(".sps-trial-loading")) return null;
        return {graph, label: label(), marks: JSON.stringify([Array.from(trace.x), Array.from(trace.y)])};
      }
      const samples = [];
      const base = snapshot();
      if (!base) throw Error("Initial plot unavailable. Use Full and a static plot with fixations.");
      const refs = expected.length ? expected : [{label: base.label, marks: base.marks}];
      if (refs[0].label !== base.label || refs[0].marks !== base.marks) {
        throw Error("The starting trial changed between sessions.");
      }
      for (let i = 0; i < 42; i++) {
        const before = snapshot();
        const k = (i + 1) % 2;
        const dir = k ? "next" : "prev";
        const control = button(dir);
        if (!before || !control || control.disabled) throw Error("Cannot navigate at click " + i);
        const y = control.getBoundingClientRect().top;
        const start = performance.now();
        control.click();
        let visible, select, rendered;
        while (performance.now() - start < 12000) {
          await paint();
          if (!select && label() && label() !== before.label) select = performance.now() - start;
          const fresh = snapshot();
          if (!fresh || fresh.graph === before.graph || fresh.label === before.label ||
              fresh.marks === before.marks) continue;
          if (refs[k] && (refs[k].label !== fresh.label || refs[k].marks !== fresh.marks)) {
            throw Error("Trial and plotted coordinates disagree at click " + i);
          }
          refs[k] ??= {label: fresh.label, marks: fresh.marks};
          rendered = performance.now() - start;
          // A subsequent animation frame allows the browser a paint opportunity.
          await paint();
          if (snapshot()?.graph !== fresh.graph) continue;
          visible = performance.now() - start;
          break;
        }
        if (!visible) throw Error("No new, distinct plot by the deadline at click " + i);
        const dy = Math.abs(button(dir).getBoundingClientRect().top - y);
        if (i >= 2 && dir === "next") samples.push({select, rendered, visible, dy});
        await new Promise(resolve => setTimeout(resolve, 90));
      }
      return {samples, refs};
    }, targets);
    if (!pass) targets.push(...stats.refs);
    const measures = {};
    for (const field of ["select", "rendered", "visible", "dy"]) {
      const values = stats.samples.map(v => v[field]).sort((a, b) => a - b);
      measures[field] = {
        median: Math.round((values[9] + values[10]) / 2),
        p95: Math.round(values[18]),
        max: Math.round(values[19]),
      };
    }
    sessions.push(measures);
  }
  return {units: "ms for times, px for dy", sessions};
}
