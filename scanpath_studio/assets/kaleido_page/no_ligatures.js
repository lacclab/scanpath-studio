// Loaded on Kaleido's page after plotly.js. An SVG export is the SVG that
// Plotly.toImage returns, and a PDF export is Chrome printing that same SVG.
// Chrome shapes the text with the font's ligatures, and fonts such as Calibri
// and Carlito draw "ti" as one glyph that the PDF maps to no letters, so a
// reader can neither search nor copy "time" or "Position". A stylesheet in the
// SVG turns ligatures off: each letter is its own glyph and keeps its
// character, in the SVG file and in the PDF printed from it.
(function () {
  var RULE = "<style>text,tspan{font-variant-ligatures:none!important}</style>";
  var DATA_URL = "data:image/svg+xml,";

  function withoutLigatures(svg) {
    return svg.replace(/<svg\b[^>]*>/, function (tag) {
      return tag + RULE;
    });
  }

  // The PDF's data URL is percent-encoded. The rule goes in encoded after the
  // root tag's first ">", so a large figure is not decoded and encoded again.
  function urlWithoutLigatures(url) {
    var root = url.indexOf("%3Csvg", DATA_URL.length);
    var end = root < 0 ? -1 : url.indexOf("%3E", root);
    if (end < 0) {
      return url;
    }
    end += 3;
    return url.slice(0, end) + encodeURIComponent(RULE) + url.slice(end);
  }

  var toImage = Plotly.toImage;
  Plotly.toImage = function (gd, opts) {
    return toImage.apply(this, arguments).then(function (data) {
      if (!opts || opts.format !== "svg" || typeof data !== "string") {
        return data;
      }
      return data.indexOf(DATA_URL) === 0
        ? urlWithoutLigatures(data)
        : withoutLigatures(data);
    });
  };
})();
