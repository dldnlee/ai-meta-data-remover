// Test harness: node web/test/run.js IN OUT [--strip-icc] [--no-keep-orientation]
// Writes the cleaned bytes to OUT and prints {removed, notes} as JSON.
const fs = require("fs");
const AIMeta = require("../strip.js");

(async () => {
  const [inp, out, ...flags] = process.argv.slice(2);
  const opts = { keepIcc: !flags.includes("--strip-icc"), keepOrientation: !flags.includes("--no-keep-orientation") };
  try {
    const res = await AIMeta.cleanBytes(new Uint8Array(fs.readFileSync(inp)), opts);
    fs.writeFileSync(out, res.data);
    console.log(JSON.stringify({ ok: true, format: res.format, removed: res.removed, notes: res.notes }));
  } catch (e) {
    console.log(JSON.stringify({ ok: false, error: String(e.message || e), isMetadataError: e instanceof AIMeta.MetadataError }));
  }
})();
