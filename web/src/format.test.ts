import assert from "node:assert/strict";
import { test } from "node:test";
import {
  formatMoney,
  formatPctPoints,
  formatRatioPercent,
  periodLabel,
  toChartNumber,
} from "./format.ts";

test("money is formatted from canonical decimal strings without float rounding", () => {
  assert.equal(formatMoney("4100", "EUR", 2), "EUR 4,100.00");
  assert.equal(formatMoney("48100", "EUR", 2), "EUR 48,100.00");
  assert.equal(formatMoney("-22085", "EUR", 2), "EUR −22,085.00");
  assert.equal(formatMoney("0", "EUR", 2), "EUR 0.00");
  assert.equal(formatMoney("0", "EUR", 2, { signed: true }), "EUR 0.00");
  assert.equal(formatMoney("125", "EUR", 2, { signed: true }), "EUR +125.00");
});

test("unavailable values are not zero", () => {
  assert.equal(formatMoney(null, "EUR", 2), "—");
  assert.equal(formatMoney(undefined, "EUR", 2), "—");
});

test("zero-exponent currencies keep integer formatting", () => {
  assert.equal(formatMoney("1000", "JPY", 0), "JPY 1,000");
});

test("ratios are presented as percentages only at the display boundary", () => {
  assert.equal(formatRatioPercent("0.7803534303534303534303534304"), "78.04%");
  assert.equal(formatRatioPercent("1"), "100.00%");
  assert.equal(formatRatioPercent(null), "—");
});

test("the aggregate revenue variance percentage is 9.32%, not the account's 13.67%", () => {
  // Presented from the kernel's aggregate ratio 4,100 / 44,000.
  assert.equal(formatRatioPercent("0.09318181818181818181818181818"), "9.32%");
  // The subscription account's ratio must render differently; mixing them is
  // the regression this guards.
  assert.equal(formatRatioPercent("0.1366666666666666666666666667"), "13.67%");
});

test("percentage-point differences carry an explicit sign", () => {
  assert.equal(formatPctPoints("0.0303534303534303534303534304"), "+3.04 pp");
  assert.equal(formatPctPoints("-0.0125"), "−1.25 pp");
});

test("negative ratios use the typographic minus sign", () => {
  assert.equal(formatRatioPercent("-0.4591476091476091476091476091"), "−45.91%");
});

test("period labels are deterministic", () => {
  assert.equal(periodLabel("2026-11"), "November 2026");
  assert.equal(periodLabel("not-a-period"), "not-a-period");
});

test("chart conversion is presentation-only and rejects non-finite input", () => {
  assert.equal(toChartNumber("4100"), 4100);
  assert.equal(toChartNumber(null), null);
  assert.equal(toChartNumber("not-a-number"), null);
});
