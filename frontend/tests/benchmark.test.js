import test from "node:test";
import assert from "node:assert/strict";
import { csvReport } from "../src/benchmark.js";

test("one row per device or frame, missing values stay blank and private names are omitted", () => {
  const item = {
    filename: "=private.blend", id: "a1234", format: "PNG",
    benchmark: { engine: "CYCLES", samples: 64, first: 9, last: 9, fps: null, readings: [
      { poll: true, elapsed: 0, gpus: [] },
      { poll: true, elapsed: 2, frame: 9, gpus: [{ index: 0, load: 0, temp: null }, { index: 1, power: 38.2 }] },
      { written: 9, elapsed: 3, seconds: 2.5 },
    ] },
  };
  const csv = csvReport(item);
  assert.ok(!csv.includes("private"));
  const rows = csv.trimEnd().split("\r\n").map(row => row.split(","));
  assert.equal(rows.length, 5);
  assert.equal(rows[1][17], "standard");
  assert.ok(rows.every(row => row.length === 22));
  assert.deepEqual(rows[1].slice(11, 17), Array(6).fill(""));
  assert.deepEqual(rows[2].slice(11, 17), ["0", "0", "", "", "", ""]);
  assert.equal(rows[3][16], "38.2");
  assert.deepEqual(rows[4].slice(7, 11), ["frame", "3", "9", "2.5"]);
});
