import assert from "node:assert/strict";
import { test } from "node:test";
import { codeLabel, recordLabel, recordValueText } from "./ukData.js";
import { shortSource } from "../ui/story.js";

test("material deprivation rows name their question suite", () => {
  const label = recordLabel(
    {
      measure: "material_deprivation",
      group: "children",
      unit: "percent",
      question_suite: "2023/24 suite of questions",
    },
    [],
  );
  assert.equal(label, "Material deprivation · Children · 2023/24 questions · rate");
});

test("a differently defined official figure is named by its own measure", () => {
  const label = recordLabel(
    {
      id: "lilee.england.percent.2025",
      preset: "lilee_low_income_leg",
      geography: "england",
      unit: "percent_of_households",
      differently_defined: true,
    },
    [],
  );
  assert.equal(label, "LILEE fuel poverty (full measure) · England");
  const count = recordLabel(
    {
      id: "affordability10.england.millions.2025",
      preset: "energy_burden_10pct",
      geography: "england",
      unit: "millions_of_households",
      differently_defined: true,
    },
    [],
  );
  assert.equal(count, "Energy spending above 10% of income · England · number of households");
});

test("percentage-point settings read as pp, not percent", () => {
  assert.equal(recordValueText({ value: 2, unit: "percentage_points" }), "2.0 pp");
  assert.equal(recordValueText({ value: 9.4, unit: "percent" }), "9.4%");
});

test("short source names never leave a bracket open", () => {
  assert.equal(
    shortSource("povcalc preset choice (UK design section 2.3: 40% line reported)"),
    "povcalc preset choice",
  );
  assert.equal(codeLabel("modified_oecd"), "Modified OECD");
  assert.equal(codeLabel("COUPLE_2"), "Couple, 2 children");
});
