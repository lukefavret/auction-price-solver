// usage: node run.mjs SITE_DIR BOARDS.json OUT.jsonl START STEP
import fs from "node:fs";
const [site, boardsPath, outPath, start, step] = process.argv.slice(2);
const { simulateAutomatic, estimateOccupancy } = await import(site + "/screen-share/automatic.mjs");
const { searchCombinations, quickCalculation } = await import(site + "/engine.mjs");
const { refineScopedSearch } = await import(site + "/value-range.mjs");
const catalog = JSON.parse(fs.readFileSync(site + "/catalog.json", "utf8"));
const boards = JSON.parse(fs.readFileSync(boardsPath, "utf8"));
for (let i = Number(start); i < boards.length; i += Number(step)) {
  const b = boards[i]; const rec = { file: b.file };
  try {
    const occ = estimateOccupancy(b.input.items, b.input.clues, catalog);
    const input = { ...b.input, n: occ.n, exactOccupancy: occ.exact };
    const r = simulateAutomatic(catalog, input, {});
    Object.assign(rec, { n: occ.n, exactN: occ.exact, count: r.count, mean: r.mean, p10: r.p10, p50: r.p50, p90: r.p90, err: r.error, limited: r.searchLimitReached, nFinal: r.n });
    const r2 = simulateAutomatic(catalog, { ...b.input, n: b.trueN, exactOccupancy: true }, {});
    Object.assign(rec, { oracle: { count: r2.count, mean: r2.mean, p10: r2.p10, p90: r2.p90, err: r2.error } });
  } catch (e) { rec.err = String(e); }
  try { // manual "live" tab: numeric clues only, plus the in-game floor
    const clues = b.input.clues.map((c, j) => ({ id: j + 1, kind: c.kind, value: c.kind === "avg" ? Math.round(c.value * 100) : c.value,
      scope: c.kind === "area" ? { rarity: c.rarity || "" } : { rarity: c.rarity || "", type: c.type || "", shape: "", cells: c.cells || "" } }));
    if (clues.length) {
      const q = searchCombinations(catalog, clues, [], "auto", { maxItems: 45, scoped: true });
      const rr = refineScopedSearch(catalog, clues, q, 45);
      rec.manual = rr.valueRange ? { min: rr.valueRange.min, max: rr.valueRange.max, complete: rr.valueRange.complete, nsol: rr.solutions?.length } : { none: true };
    } else rec.manual = { noclues: true };
  } catch (e) { rec.manual = { err: String(e) }; }
  fs.appendFileSync(outPath, JSON.stringify(rec) + "\n");
}
