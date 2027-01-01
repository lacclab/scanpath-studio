// As part of an exported file, Scanpath Studio's code may be shared under any
// terms, but not as a general figure program: see "Additional permission for
// exported files" in NOTICE,
// https://github.com/lacclab/scanpath-studio/blob/main/NOTICE

// All geometry inside the assembled SVG is in PostScript points. A panel crop
// stays in its source SVG's coordinates, including the original plot margins.
const input = JSON.parse(document.getElementById("project-data").textContent);
const NS = "http://www.w3.org/2000/svg",
  XL = "http://www.w3.org/1999/xlink";
const PT = 72 / 25.4,
  presets = {
    "Paper column": 85,
    "Full-width paper": 170,
    "Full slide": 338.6666667,
    "Half slide": 169.3333333,
  };
const $ = (id) => document.getElementById(id);
const clone = structuredClone;
const svg = (tag, attrs = {}, label = null) => {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (label !== null) n.textContent = label;
  return n;
};
const finite = (x, lo, hi) => Number.isFinite(x) && x >= lo && x <= hi;
const clip = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const fmt = (x) => Number(x.toFixed(2)).toString();
const ptText = (x, y, t, size, attrs = {}) =>
  svg(
    "text",
    {
      x,
      y,
      "font-family": "Arial, sans-serif",
      "font-size": size,
      fill: "#263846",
      ...attrs,
    },
    t
  );
const plain = (s) =>
  String(s ?? "")
    .replace(/<br\s*\/?\s*>/gi, " ")
    // Strip Plotly's inline formatting while preserving literal angle brackets
    // in stimulus text. Labels and descriptions are inserted as text nodes.
    .replace(/<\/?(?:b|i|em|strong|sup|sub|u|s|span|a)(?:\s+[^<>]*)?\s*>/gi, "");
const ctx = document.createElement("canvas").getContext("2d");
function textWidth(text, size) {
  ctx.font = size + "px Arial";
  return ctx.measureText(text).width;
}
function lines(text, w, size) {
  const out = [];
  for (const paragraph of text.split("\n")) {
    let line = "";
    for (const word of paragraph.split(/\s+/).filter(Boolean)) {
      const next = line ? line + " " + word : word;
      if (line && textWidth(next, size) > w) {
        out.push(line);
        line = word;
      } else line = next;
      if (textWidth(line, size) > w) {
        let piece = "";
        for (const ch of line) {
          if (piece && textWidth(piece + ch, size) > w) {
            out.push(piece);
            piece = "";
          }
          piece += ch;
        }
        line = piece;
      }
    }
    out.push(line);
  }
  return out;
}
function check(doc) {
  if (
    doc?.schema !== "scanpath-studio/publication/1" ||
    !Array.isArray(doc.sources) ||
    !Array.isArray(doc.panels)
  )
    throw Error("Choose a Scanpath Studio publication recipe.");
  if (
    !["Software", "Comment", "Source"].every(
      (key) =>
        typeof doc.citation?.[key] === "string" && doc.citation[key].trim()
    )
  )
    throw Error("The publication recipe is missing its software citation.");
  if (
    doc.heat != null &&
    (!Number.isFinite(doc.heat.min) ||
      !Number.isFinite(doc.heat.max) ||
      doc.heat.min < 0 ||
      doc.heat.max <= doc.heat.min ||
      !Array.isArray(doc.heat.scale) ||
      doc.heat.scale.length < 2 ||
      doc.heat.scale.some(
        (stop) =>
          !Array.isArray(stop) ||
          stop.length !== 2 ||
          !finite(stop[0], 0, 1) ||
          typeof stop[1] !== "string"
      ))
  )
    throw Error("The saved heatmap scale has invalid limits or colors.");
  if (
    !finite(doc.width, 10, 1000) ||
    !finite(doc.dpi, 50, 1200) ||
    !finite(doc.minimum, 1, 72) ||
    !finite(doc.maxHeight, 10, 2000) ||
    !finite(doc.gap, 0, 100) ||
    !["row", "stack", "grid"].includes(doc.layout)
  )
    throw Error("Check the dimensions, resolution and panel layout.");
  const ids = new Set();
  for (const source of doc.sources) {
    if (
      typeof source?.id !== "string" ||
      ids.has(source.id) ||
      !Array.isArray(source.figure?.data)
    )
      throw Error("Invalid or duplicate panel source.");
    const layout =
      source.figure.layout === undefined ? {} : source.figure.layout;
    if (
      !layout ||
      typeof layout !== "object" ||
      Array.isArray(layout) ||
      (layout.images !== undefined && !Array.isArray(layout.images))
    )
      throw Error("The source figure has an invalid layout or image layer.");
    const images = [...(layout.images || [])];
    for (const trace of source.figure.data) {
      if (!trace || typeof trace !== "object" || Array.isArray(trace))
        throw Error("A source figure contains an invalid plot trace.");
      if (trace.type === "image") images.push(trace);
    }
    for (const image of images) {
      if (!image || typeof image !== "object" || Array.isArray(image))
        throw Error("The source figure has an invalid image layer.");
      if (
        image.source &&
        image.visible !== false &&
        image.visible !== "legendonly" &&
        (typeof image.source !== "string" ||
          image.source.slice(0, 11).toLowerCase() !== "data:image/")
      ) {
        throw Error(
          "Embed the source image in the Plotly figure before exporting. An offline publication figure cannot load an image from a URL or file path."
        );
      }
    }
    ids.add(source.id);
  }
  for (const p of doc.panels) {
    if (
      !ids.has(p?.source) ||
      !Array.isArray(p.labels) ||
      (p.crop != null && !validBox(p.crop))
    )
      throw Error("The recipe has an invalid panel or crop.");
    for (const l of p.labels) {
      if (
        !l ||
        ![l.x, l.y, l.dx, l.dy].every(Number.isFinite) ||
        typeof l.text !== "string"
      )
        throw Error("A pinned label has invalid coordinates.");
      if (
        l.segment != null &&
        (!Array.isArray(l.segment) ||
          l.segment.length !== 4 ||
          !l.segment.every(Number.isFinite))
      )
        throw Error("A pinned saccade needs two finite endpoint positions.");
    }
  }
  return doc;
}
const validBox = (b) =>
  Array.isArray(b) &&
  b.length === 4 &&
  b.every(Number.isFinite) &&
  b[2] > 0 &&
  b[3] > 0;
const byId = (id) => doc.sources.find((s) => s.id === id);
let doc = check(input.project),
  active = 0,
  currentSheet = null,
  cells = [],
  warnings = [],
  revision = 0;
const cache = new Map();
function clock(source) {
  return source?.figure.layout?.meta?.scanpath_frame_times_ms || [];
}
function printable(source, p) {
  const f = source.figure,
    sourceMeta = f.layout?.meta || {},
    {scanpath_fixation_steps, ...printMeta} = sourceMeta,
    lo = clone({...f.layout, meta: printMeta}),
    times = clock(source);
  const data = clone(f.data);
  if (f.frames?.length) {
    const index = clip(Math.trunc(p.frame || 0), 0, f.frames.length - 1);
    const frame = lo.meta?._scanpath_terminal_frame
      ? frameAtTime(
          f.frames[0],
          scanpath_fixation_steps,
          times[clip(p.frame || 0, 0, times.length - 1)] || 0,
          "poster"
        )
      : f.frames[index];
    for (const [i, change] of frame.data.entries()) {
      const k = frame.traces?.[i] ?? i;
      data[k] = {
        ...data[k],
        ...clone(change),
        marker: { ...data[k].marker, ...change.marker },
      };
    }
    // Height also includes Plotly's safety buffer. Only the reserved
    // margin belongs to the controls. Preserve any title above the plot.
    const trim = source.transport || 0;
    const margin = sourceMeta.scanpath_transport?.margin ?? trim;
    lo.height = Math.max(10, (lo.height || 600) - trim);
    lo.margin = { ...lo.margin, t: Math.max(0, (lo.margin?.t || 0) - margin) };
    lo.updatemenus = [];
    lo.sliders = [];
  }
  if (p.legendNames)
    for (const tr of data)
      if (Object.hasOwn(p.legendNames, tr.name))
        tr.name = p.legendNames[tr.name];
  if (p.legendStack) {
    // Every legend drawn as a row joins the one column.
    for (const tr of data)
      if (lo[tr.legend]?.orientation === "h") tr.legend = "legend";
    lo.legend = {
      ...lo.legend,
      orientation: "v",
      x: 1,
      xanchor: "right",
      y: 1,
      yanchor: "top",
    };
  }
  const hidden = lo.meta?.publication_hidden_heatmap;
  if (hidden && doc.heat) {
    data.push(clone(hidden));
  }
  const heat = data.find((t) => t.meta?.publication_heatmap);
  if (
    doc.heat &&
    heatInfo(source) &&
    heat?.meta.publication_heatmap.measure === doc.heat.measure &&
    heat.meta.publication_heatmap.norm === doc.heat.norm
  ) {
    const spec = heat.meta.publication_heatmap,
      scale = doc.heat.scale,
      transform = (x) => (spec.norm === "Log" ? Math.log1p(x) : x);
    const low = transform(doc.heat.min),
      high = transform(doc.heat.max);
    const shapes = (lo.shapes || []).filter((sh) => sh.name === spec.tag);
    if (shapes.length === spec.values.length) {
      for (const [i, sh] of shapes.entries()) {
        sh.fillcolor = sampleColor(
          scale,
          clip((transform(spec.values[i]) - low) / (high - low), 0, 1)
        );
        if (doc.heat.opacity != null) sh.opacity = doc.heat.opacity;
      }
      const raw = [
        doc.heat.min,
        (doc.heat.min + doc.heat.max) / 2,
        doc.heat.max,
      ];
      heat.marker = {
        ...heat.marker,
        cmin: low,
        cmax: high,
        colorscale: scaleAsDrawn(
          scale,
          shapes[0]?.opacity ?? 1,
          lo.plot_bgcolor
        ),
        showscale: !doc.heat.shared,
        colorbar: {
          ...heat.marker.colorbar,
          title: { text: spec.measure },
          tickvals: raw.map(transform),
          ticktext: raw.map(fmt),
        },
      };
    }
  }
  for (let i = 0; i < data.length; i++) data[i].uid = "pub" + i;
  return {
    data,
    layout: {
      ...lo,
      width: Math.round(lo.width || 900),
      height: Math.round(lo.height || 520),
      autosize: false,
    },
  };
}
// A color bar is drawn opaque, so its colors are mixed with the paper as the
// see-through word boxes are (`plots._colorscale_as_drawn`).
function scaleAsDrawn(scale, opacity, paper) {
  ctx.save();
  const stops = scale.map(([at, css]) => {
    ctx.globalAlpha = 1;
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, 1, 1);
    if (paper) {
      ctx.fillStyle = paper;
      ctx.fillRect(0, 0, 1, 1);
    }
    ctx.globalAlpha = opacity;
    ctx.fillStyle = css;
    ctx.fillRect(0, 0, 1, 1);
    const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
    return [at, `rgb(${r},${g},${b})`];
  });
  ctx.restore();
  return stops;
}
function sampleColor(scale, x) {
  const index = scale.findIndex((v) => v[0] >= x),
    b = scale[index < 0 ? scale.length - 1 : index],
    a = scale[Math.max(0, (index < 0 ? scale.length - 1 : index) - 1)];
  function rgb(css) {
    ctx.fillStyle = css;
    ctx.fillRect(0, 0, 1, 1);
    return ctx.getImageData(0, 0, 1, 1).data;
  }
  const c = rgb(a[1]),
    d = rgb(b[1]),
    f = b[0] > a[0] ? (x - a[0]) / (b[0] - a[0]) : 0;
  return (
    "rgb(" +
    [0, 1, 2].map((i) => Math.round(c[i] + (d[i] - c[i]) * f)).join(",") +
    ")"
  );
}
function heatInfo(s) {
  if (!s) return null;
  const bars = s.figure.data.filter((t) => t.meta?.publication_heatmap),
    bar = bars[0] || s.figure.layout?.meta?.publication_hidden_heatmap;
  if (!bar || bars.length > 1) return null;
  const info = bar.meta.publication_heatmap;
  return (s.figure.layout?.shapes || []).filter((sh) => sh.name === info.tag)
    .length === info.values.length
    ? bar
    : null;
}
function cropBox(p, art) {
  const [x, y, w, h] = p.crop || [0, 0, art.w, art.h];
  const l = clip(x, 0, art.w - 1),
    t = clip(y, 0, art.h - 1);
  return [
    l,
    t,
    Math.max(1, Math.min(w, art.w - l)),
    Math.max(1, Math.min(h, art.h - t)),
  ];
}
function isEventTrace(tr, name) {
  const role = tr.meta?.scanpath_role;
  if (role) return ["event", "number", "outline", "highlight", "current"].includes(role);
  if (typeof tr.meta === "string") return false;
  // Older saved figures do not identify their symbols.
  if (tr.meta?.publication_order) return true;
  if (name === "words" || name === "Raw gaze" || name === tr.legendgroup + " · raw gaze")
    return false;
  if (tr.mode?.includes("markers")) return true;
  if (tr.mode !== "text") return false;
  // Heart markers draw their outline in a second text trace. Their fixation
  // numbers also occupy a separate trace, for both single and paired readings.
  return name === "Fixation index" || name === tr.legendgroup + " · index" ||
    ["♥", "♡"].includes(tr.text?.[0]);
}
async function capture(source, p) {
  const key = JSON.stringify([
    source.id,
    p.frame,
    p.legendStack,
    p.legendNames,
    doc.heat,
  ]);
  if (cache.has(key)) return cache.get(key);
  const { data, layout } = printable(source, p),
    gd = document.createElement("div");
  $("drawing").append(gd);
  try {
    await Plotly.newPlot(gd, data, layout, {
      staticPlot: true,
      displayModeBar: false,
      responsive: false,
    });
    const uri = await Plotly.toImage(gd, {
      format: "svg",
      width: layout.width,
      height: layout.height,
    });
    const xml = uri.includes(";base64,")
      ? atob(uri.split(",")[1])
      : decodeURIComponent(uri.slice(uri.indexOf(",") + 1));
    const root = new DOMParser().parseFromString(
      xml,
      "image/svg+xml"
    ).documentElement;
    if (root.localName !== "svg")
      throw Error("The figure renderer did not return SVG.");
    // Only Plotly-generated artwork enters the proof DOM. Imported figure text
    // is rendered by Plotly first. Remove links from the static illustration.
    root
      .querySelectorAll("script,foreignObject,style,iframe")
      .forEach((e) => e.remove());
    root.querySelectorAll("*").forEach((e) => {
      for (const attr of [...e.attributes]) {
        if (
          attr.name.toLowerCase().startsWith("on") ||
          (attr.localName === "href" &&
            !attr.value.startsWith("#") &&
            !/^data:image\/(png|jpeg|webp|gif);base64,/i.test(attr.value))
        )
          e.removeAttributeNode(attr);
      }
    });
    const words = [],
      events = [],
      texts = [],
      wordTraces = new Map();
    for (const [i, tr] of gd._fullData.entries()) {
      if (tr.visible === false || tr.visible === "legendonly") continue;
      const xa = gd._fullLayout[(tr.xaxis || "x").replace("x", "xaxis")],
        ya = gd._fullLayout[(tr.yaxis || "y").replace("y", "yaxis")];
      if (!xa || !ya) continue;
      const group = root.querySelector(".tracepub" + i);
      // Edited legend labels do not change the scientific role of a trace.
      const name = source.figure.data[i]?.name;
      const role = tr.meta?.scanpath_role;
      const eventTrace = source.kind !== "chart" && isEventTrace(tr, name);
      const wordTrace = role ? role === "word" :
        name === "words" && !tr.meta?.publication_order;
      for (const pt of gd.calcdata[i] || []) {
        const j = pt.i;
        if (
          !Number.isInteger(j) ||
          !Number.isFinite(pt.x) ||
          !Number.isFinite(pt.y)
        )
          continue;
        const x = xa._offset + xa.c2p(pt.x),
          y = ya._offset + ya.c2p(pt.y);
        if (!Number.isFinite(x + y)) continue;
        if (wordTrace) {
          const name = plain(tr.text?.[j]);
          if (name) {
            const word = { x, y, text: name, axis: tr.xaxis + tr.yaxis };
            words.push(word);
            if (!wordTraces.has(i)) wordTraces.set(i, []);
            wordTraces.get(i).push(word);
          }
        } else if (eventTrace && (role ? role === "event" :
          tr.meta?.publication_order || tr.mode?.includes("markers"))) {
          const detail = plain(tr.customdata?.[j]),
            match = detail.match(/\bFixation\s+(\d+)\b/i);
          const order =
            tr.meta?.publication_order?.[j] ??
            match?.[1] ??
            (/^\d+$/.test(tr.text?.[j]) ? tr.text[j] : null);
          const onset = tr.meta?.publication_onset?.[j];
          const recorded = tr.meta?.publication_recorded_clock;
          if (order != null)
            events.push({
              x,
              y,
              index: Number(order),
              key: tr.meta?.publication_event?.[j] ?? String(order),
              onset,
              spatial: tr.meta?.publication_spatial ?? !!(xa.scaleanchor || ya.scaleanchor),
              recorded: Array.isArray(recorded) ? recorded[j] : recorded,
              axis: [
                tr.xaxis + tr.yaxis,
                tr.meta?.publication_reading || tr.legendgroup,
              ]
                .filter(Boolean)
                .join(" · "),
              detail,
            });
        }
      }
      if (group && eventTrace) {
        group.setAttribute("data-events", "1");
        if (role === "outline" || (role === "event" && tr.mode === "text"))
          group.setAttribute("data-glyph", "1");
      }
      if (
        group && source.kind !== "chart" && tr.mode === "lines"
      )
        group.setAttribute("data-sequence", "1");
    }
    // getBBox uses the actual rendered typeface, including legend and axis text.
    const measure = document.importNode(root, true);
    $("drawing").append(measure);
    try {
      const matrix = measure.getCTM().inverse(),
        wordByNode = new Map();
      for (const [trace, rows] of wordTraces) {
        const wordNodes = measure.querySelectorAll(
          ".tracepub" + trace + " .textpoint text"
        );
        wordNodes.forEach((n, index) => {
          if (rows[index]) wordByNode.set(n, rows[index]);
        });
      }
      for (const t of measure.querySelectorAll("text")) {
        if (!t.textContent.trim() || t.closest("[data-glyph]")) continue;
        const b = t.getBBox(),
          m = matrix.multiply(t.getCTM()),
          pt = new DOMPoint(
            b.x + b.width / 2,
            b.y + b.height / 2
          ).matrixTransform(m);
        const word = wordByNode.get(t);
        if (word) {
          const corners = [
            [b.x, b.y],
            [b.x + b.width, b.y],
            [b.x, b.y + b.height],
            [b.x + b.width, b.y + b.height],
          ].map(([x, y]) => new DOMPoint(x, y).matrixTransform(m));
          word.bounds = [
            Math.min(...corners.map((q) => q.x)),
            Math.min(...corners.map((q) => q.y)),
            Math.max(...corners.map((q) => q.x)),
            Math.max(...corners.map((q) => q.y)),
          ];
        }
        if (b.width && b.height)
          texts.push({
            x: pt.x,
            y: pt.y,
            w: b.width * Math.hypot(m.a, m.b),
            h: b.height * Math.hypot(m.c, m.d),
            size:
              parseFloat(getComputedStyle(t).fontSize) * Math.hypot(m.a, m.b),
            word: !!word,
            legend: !!t.closest(".legend,.legend2,.legend3,.legend4"),
            annotation: !!t.closest(".annotation"),
            event: !!t.closest("[data-events]"),
          });
      }
    } finally {
      measure.remove();
    }
    const a = { root, w: layout.width, h: layout.height, words, events, texts };
    if (cache.size >= 12) cache.delete(cache.keys().next().value);
    cache.set(key, a);
    return a;
  } finally {
    Plotly.purge(gd);
    gd.remove();
  }
}
function scoped(art, id, isolate) {
  const root = art.root.cloneNode(true),
    ids = new Map();
  if (isolate)
    root
      .querySelectorAll("[data-events],[data-sequence]")
      .forEach((n) => n.remove());
  for (const n of root.querySelectorAll("[id]")) {
    ids.set(n.id, id + n.id);
    n.id = id + n.id;
  }
  for (const n of root.querySelectorAll("*"))
    for (const a of [...n.attributes]) {
      let v = a.value.replace(/url\(#([^)]+)\)/g, (m, k) =>
        ids.has(k) ? "url(#" + ids.get(k) + ")" : m
      );
      if (a.localName === "href" && v.startsWith("#") && ids.has(v.slice(1)))
        v = "#" + ids.get(v.slice(1));
      if (v !== a.value) n.setAttributeNS(a.namespaceURI, a.name, v);
    }
  return root;
}
// The reading time, in seconds, that a replay panel's suggested caption names.
const frameTime = (p, s) => fmt((clock(s)[p.frame || 0] || 0) / 1000);
// The widest of those times over the panel's clip interval.
function widestTime(p, s) {
  const times = clock(s),
    last = times.length - 1,
    end = clip(p.end ?? last, 0, last);
  let widest = "",
    most = -1;
  for (let i = clip(p.start ?? 0, 0, last); i <= end; i++) {
    const t = fmt((times[i] || 0) / 1000),
      w = textWidth(t, 9);
    if (w > most) [widest, most] = [t, w];
  }
  return widest;
}
function draft(alt = false, panels = doc.panels, time = frameTime) {
  const result = panels
    .map((p, i) => {
      const s = byId(p.source),
        layout = s.figure.layout || {},
        info = heatInfo(s)?.meta.publication_heatmap;
      let desc = s.description || s.title;
      if (alt && p.title && p.title !== desc) desc = p.title + ". " + desc;
      if (s.kind === "chart") {
        const axes = [layout.xaxis, layout.yaxis]
          .map((a) => plain(a?.title?.text))
          .filter(Boolean);
        if (axes.length) desc += ". Axes: " + axes.join(" and ");
      }
      if (info) {
        const range =
          doc.heat?.measure === info.measure && doc.heat.norm === info.norm
            ? [doc.heat.min, doc.heat.max]
            : heatInfo(s).meta.word_heatmap_range;
        desc +=
          ". " +
          info.measure +
          " (" +
          range.map(fmt).join("–") +
          ", " +
          info.norm.toLowerCase() +
          " scale)";
      }
      const ls = p.labels.map((l) => l.text).join(", ");
      return (
        (panels.length > 1 ? letter(i) + ". " : "") +
        desc +
        (p.crop ? " (detail)" : "") +
        (ls ? ". " + ls : "") +
        (clock(s).length ? " · " + time(p, s) + " s" : "")
      );
    })
    .join(alt ? " " : "\n");
  const refs = [
    ...new Set(panels.flatMap((p) => byId(p.source).references || [])),
  ];
  return result + (!alt && refs.length ? "\n" + refs.join(" ") : "");
}
const letter = (i) => String.fromCharCode(65 + i);
// `steady` draws a frame of a replay clip, which shares one sheet size with
// every other frame of the clip and with its poster.
function build(arts, panels, steady = false) {
  const W = doc.width * PT,
    slide = ["Full slide", "Half slide"].includes(doc.destination),
    gap = doc.gap,
    cols =
      doc.layout === "row"
        ? arts.length
        : doc.layout === "grid"
        ? Math.min(2, arts.length)
        : 1;
  const pad = Math.min(10, W * 0.025),
    cw = (W - 2 * pad - gap * (cols - 1)) / cols,
    size = slide ? 18 : 9,
    bodyW = W - pad * 2;
  if (cw < 10)
    throw Error("Increase the figure width or reduce the gap between panels.");
  // An emptied caption box prints no caption and takes no room.
  const caption = doc.caption ?? draft(false, panels),
    cl = !caption.trim()
      ? []
      : doc.captionPlacement === "Wrap"
      ? lines(caption, bodyW, size)
      : doc.captionPlacement === "Single line"
      ? [caption.replaceAll("\n", " ")]
      : [];
  // The suggested caption ends with each frame's reading time, which can wrap
  // onto another line. A clip holds room for the widest time in its interval.
  const captionLines =
    steady && doc.caption == null && doc.captionPlacement === "Wrap"
      ? Math.max(
          cl.length,
          lines(draft(false, panels, widestTime), bodyW, size).length
        )
      : cl.length;
  const disclosure = [
    ...new Set(
      panels.flatMap((p) =>
        (byId(p.source).figure.layout?.annotations || [])
          .filter((a) => a.name === "illustration_label")
          .map((a) => plain(a.text))
      )
    ),
  ].join(" · ");
  const credit = disclosure ? lines(disclosure, bodyW, size) : [];
  const hasHeat =
    doc.heat?.shared &&
    panels.some(
      (p) =>
        heatInfo(byId(p.source))?.meta.publication_heatmap.measure ===
          doc.heat.measure &&
        heatInfo(byId(p.source))?.meta.publication_heatmap.norm ===
          doc.heat.norm
    );
  const footer =
    (captionLines + credit.length) * size * 1.32 + (hasHeat ? size * 4 : 0);
  const parts = arts.map((a, i) => {
    const panel = panels[i],
      box = cropBox(panel, a),
      over = panel.overview && panel.crop;
    const headings =
      panels.length > 1 || doc.headings
        ? lines(
            (panels.length > 1 ? letter(i) + "  " : "") + panel.title,
            cw,
            size
          )
        : [];
    return {
      box,
      over,
      headings,
      heading: headings.length * size * 1.3,
      natural: (cw * box[3]) / box[2] + (over ? size * 6 : 0),
    };
  });
  const rows = Math.ceil(arts.length / cols),
    rh = [],
    hh = [];
  for (let r = 0; r < rows; r++) {
    const row = parts.slice(r * cols, (r + 1) * cols);
    rh.push(Math.max(...row.map((p) => p.natural)));
    hh.push(Math.max(...row.map((p) => p.heading)));
  }
  const H = slide
    ? 190.5 * PT
    : pad * 2 +
      footer +
      rh.reduce((a, b) => a + b, 0) +
      hh.reduce((a, b) => a + b, 0) +
      gap * (rows - 1);
  const room =
    (H - 2 * pad - footer - hh.reduce((a, b) => a + b, 0) - gap * (rows - 1)) /
    rows;
  if (slide && room < 10)
    throw Error(
      "The caption and headings leave too little room for the artwork. Shorten them or keep the caption separate."
    );
  if (!finite(H, 1, 20000))
    throw Error("Choose a wider crop or reduce the figure width.");
  const root = svg("svg", {
    xmlns: NS,
    width: doc.width + "mm",
    height: fmt(H / PT) + "mm",
    viewBox: "0 0 " + W + " " + H,
    role: "img",
  });
  root.append(
    svg("title", {}, doc.name),
    svg("desc", {}, doc.alt ?? draft(true, panels)),
    svg("metadata", {}, JSON.stringify(doc.citation)),
    svg("rect", { width: W, height: H, fill: "white" })
  );
  let y = pad,
    min = Infinity,
    positions = [],
    lettering = {};
  // Target the item that raised a warning even if its wording changes.
  const issues = new Map();
  function warn(code, message, panel = null, label = null, action = null) {
    const key = [code, panel, label].join(":");
    issues.set(key, { code, message, panel, label, action });
  }
  if (doc.gray) {
    const defs = svg("defs"),
      filter = svg("filter", { id: "publication-gray" });
    filter.append(svg("feColorMatrix", { type: "saturate", values: "0" }));
    defs.append(filter);
    root.append(defs);
  }
  for (let r = 0; r < rows; r++) {
    const height = slide ? room : rh[r];
    for (let col = 0; col < cols; col++) {
      const i = r * cols + col;
      if (i >= arts.length) break;
      const art = arts[i],
        p = panels[i],
        { box, over, headings } = parts[i],
        x = pad + col * (cw + gap);
      const oh = over ? Math.min(size * 6, height * 0.28) : 0,
        k = Math.min(cw / box[2], (height - oh) / box[3]),
        w = box[2] * k,
        h = box[3] * k,
        ox = x + (cw - w) / 2,
        oy = y + hh[r] + oh + (height - oh - h) / 2;
      if (headings.length) {
        min = Math.min(min, size);
        headings.forEach((t, j) =>
          root.append(
            ptText(x, y + (j + 1) * size * 1.22, t, size, {
              "font-weight": "bold",
            })
          )
        );
      }
      if (over) {
        const z = Math.min(cw / art.w, (oh * 0.93) / art.h),
          xx = x + (cw - art.w * z) / 2,
          yy = y + hh[r];
        const ov = scoped(art, "ov" + i + "-", false);
        setBox(ov, xx, yy, art.w * z, art.h * z, [0, 0, art.w, art.h]);
        root.append(
          ov,
          svg("rect", {
            x: xx + box[0] * z,
            y: yy + box[1] * z,
            width: box[2] * z,
            height: box[3] * z,
            fill: "none",
            stroke: "#087481",
            "stroke-width": 1,
          })
        );
      }
      const cropped = svg("svg");
      setBox(cropped, ox, oy, w, h, box);
      const artRoot = scoped(art, "p" + i + "-", p.isolate);
      artRoot.setAttribute("width", art.w);
      artRoot.setAttribute("height", art.h);
      cropped.append(artRoot);
      root.append(cropped);
      for (const t of art.texts) {
        if (p.isolate && t.event) continue;
        const visible =
          t.x >= box[0] &&
          t.x <= box[0] + box[2] &&
          t.y >= box[1] &&
          t.y <= box[1] + box[3];
        if (visible && t.size > 0) {
          const size = t.size * k;
          min = Math.min(min, size);
          const category = t.word
            ? "Words"
            : t.event
            ? "Fixation labels"
            : t.legend
            ? "Legend"
            : null;
          if (category)
            lettering[category] = Math.min(
              lettering[category] ?? Infinity,
              size
            );
        }
        if (
          (t.legend || t.annotation) &&
          t.x + t.w / 2 > box[0] &&
          t.x - t.w / 2 < box[0] + box[2] &&
          t.y + t.h / 2 > box[1] &&
          t.y - t.h / 2 < box[1] + box[3] &&
          (t.x - t.w / 2 < box[0] - 1 ||
            t.x + t.w / 2 > box[0] + box[2] + 1 ||
            t.y - t.h / 2 < box[1] - 1 ||
            t.y + t.h / 2 > box[1] + box[3] + 1)
        )
          warn(
            t.legend ? "legend-clipped" : "annotation-clipped",
            "A " +
              (t.legend ? "legend" : "figure annotation") +
              (panels.length === 1
                ? " is clipped at the figure edge."
                : " is clipped in panel " + letter(i) + "."),
            i
          );
      }
      const map = (a, b) => [ox + (a - box[0]) * k, oy + (b - box[1]) * k];
      for (const [j, l] of p.labels.entries()) {
        if (
          l.x < box[0] ||
          l.y < box[1] ||
          l.x > box[0] + box[2] ||
          l.y > box[1] + box[3]
        )
          continue;
        const [ex, ey] = map(l.x, l.y),
          lx = ex + l.dx,
          ly = ey + l.dy,
          fs = l.size || size;
        if (l.segment) {
          const [a, b, c, d] = l.segment,
            [ax, ay] = map(a, b),
            [bx, by] = map(c, d);
          cropped.append(
            svg("line", {
              x1: a,
              y1: b,
              x2: c,
              y2: d,
              stroke: "#086571",
              "stroke-width": 1 / k,
            })
          );
          const angle = Math.atan2(by - ay, bx - ax);
          cropped.append(
            svg("path", {
              d: "M 0 0 L -5 -2 L -5 2 Z",
              fill: "#086571",
              transform:
                "translate(" +
                c +
                " " +
                d +
                ") rotate(" +
                (angle * 180) / Math.PI +
                ") scale(" +
                1 / k +
                ")",
            })
          );
        }
        root.append(
          svg("line", {
            x1: ex,
            y1: ey,
            x2: lx,
            y2: ly - fs * 0.25,
            stroke: "#456372",
            "stroke-width": 0.6,
          }),
          svg("circle", { cx: ex, cy: ey, r: 1.9, fill: "#086571" })
        );
        const text = ptText(lx, ly, l.text, fs, {
          "text-anchor": "middle",
          stroke: "white",
          "stroke-width": 2.5,
          "paint-order": "stroke",
          class: "label-handle",
          "data-label": i + "," + j,
        });
        root.append(text);
        if (
          lx - textWidth(l.text, fs) / 2 < x ||
          lx + textWidth(l.text, fs) / 2 > x + cw ||
          ly - fs < y ||
          ly > oy + h
        )
          warn(
            "label-clipped",
            panels.length === 1
              ? "Move the pinned label inside the figure."
              : "Move the pinned label inside panel " + letter(i) + ".",
            i, j, "fit-label"
          );
        min = Math.min(min, fs);
      }
      positions[i] = { x: ox, y: oy, w, h, k, box, art };
    }
    y += hh[r] + height + gap;
  }
  y -= gap;
  if (hasHeat) {
    const s = doc.heat,
      x = pad,
      barW = bodyW * 0.48;
    root.append(
      ptText(
        x,
        y + size,
        s.measure + (s.norm === "Log" ? " (log scale)" : ""),
        size
      )
    );
    for (let j = 0; j < 48; j++)
      root.append(
        svg("rect", {
          x: x + (barW * j) / 48,
          y: y + size * 1.4,
          width: barW / 48 + 0.05,
          height: size * 0.65,
          fill: sampleColor(s.scale, j / 47),
          opacity: s.opacity ?? 1,
        })
      );
    root.append(
      ptText(x, y + size * 3.2, fmt(s.min), size),
      ptText(x + barW, y + size * 3.2, fmt(s.max), size, {
        "text-anchor": "end",
      })
    );
    y += size * 4;
  }
  for (const line of [...credit, ...cl]) {
    y += size * 1.32;
    root.append(ptText(pad, y - size * 0.12, line, size));
    min = Math.min(min, size);
    if (textWidth(line, size) > bodyW + 0.1)
      warn("caption-clipped", "The caption extends past the figure edge.",
        null, null, "wrap-caption");
  }
  if (Number.isFinite(min) && min < doc.minimum - 0.01)
    warn(
      "small-type",
      "Smallest lettering is " +
        fmt(min) +
        " pt. Your minimum is " +
        doc.minimum +
        " pt."
    );
  if (H / PT > doc.maxHeight + 0.1)
    warn(
      "excess-height",
      "The figure exceeds the height limit by " +
        fmt(H / PT - doc.maxHeight) +
        " mm."
    );
  if (doc.gray) {
    const group = svg("g", { filter: "url(#publication-gray)" });
    for (const n of [...root.children])
      if (!["metadata", "defs", "title", "desc"].includes(n.localName))
        group.append(n);
    root.append(group);
  }
  return {
    root,
    W,
    H,
    positions,
    min,
    lettering,
    issues: [...issues.values()],
  };
}
function setBox(n, x, y, w, h, box) {
  for (const [key, value] of Object.entries({
    x,
    y,
    width: w,
    height: h,
    viewBox: box.join(" "),
    overflow: "hidden",
  }))
    n.setAttribute(key, value);
}
async function artwork(panels = doc.panels, steady = false) {
  if (!panels.length) throw Error("Open a saved figure to export it.");
  const arts = [];
  for (const p of panels) arts.push(await capture(byId(p.source), p));
  return build(arts, panels, steady);
}
