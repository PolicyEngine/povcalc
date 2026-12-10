// Run with: npm test (node --test; no dependencies).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  peOverlayInfo,
  peSnapShelter,
  peTaxSplits,
  peTransferChipLabel,
  peTransferConcept,
  peTransferMethod,
  peTransferNoteDetail,
  peTransferOptionLabel,
  peTransferSummaryLabel,
} from "./peOverlay.js";

// The shapes scripts/build_all_artifacts.py writes into summary.json.
const PUBLISHED = {
  policyengine_overlays: {
    status: "published",
    set_id: "20261210T000000Z-abc",
    transfer_takeup: "reported receipt (CPS ASEC)",
    transfer_mode: "reported",
    school_meals_scope: "NSLP lunch only (SBP rates set to 0 by reform)",
  },
};
const LEGACY = {
  policyengine_overlays: {
    status: "legacy",
    recognized: true,
    label: "legacy overlays (no published set): policyengine-us 1.822.5 + cae6fc2, full take-up, school breakfast and lunch",
    transfer_takeup: "full take-up",
    transfer_mode: "full",
    school_meals_scope: "school breakfast and lunch",
  },
};

const allLabels = (versions) => {
  const info = peOverlayInfo(versions);
  return [
    peTransferOptionLabel(info),
    peTransferChipLabel(info),
    peTransferSummaryLabel(info, "2.184.2"),
    peTransferConcept(info),
    peTransferMethod(info, "2.184.2"),
    peTransferNoteDetail(info),
    peTaxSplits(info),
    peSnapShelter(info),
  ].join("\n");
};

test("a reported-receipt published set never reads as full take-up", () => {
  const text = allLabels(PUBLISHED);
  assert.doesNotMatch(text, /full take-up/);
  assert.doesNotMatch(text, /breakfast/);
  assert.match(text, /reported receipt/);
  assert.match(text, /NSLP lunch only/);
  assert.match(text, /PAW_TYP 2/);
  assert.match(text, /IRS SOI shares/);
  assert.doesNotMatch(text, /90\/10/);
  // The pinned build limits the utility allowance in always-SUA states to
  // units with an elderly or disabled member from August 2025.
  const shelter = peSnapShelter(peOverlayInfo(PUBLISHED));
  assert.match(shelter, /from August 2025, only to units with an elderly or disabled member/);
  assert.match(shelter, /the law took effect July 4, 2025/);
});

test("legacy and pre-record summaries read as full take-up, breakfast and lunch", () => {
  for (const versions of [LEGACY, {}, undefined]) {
    const text = allLabels(versions);
    assert.match(text, /full take-up/);
    assert.match(text, /school breakfast and lunch/);
    assert.match(text, /90\/10/);
    assert.doesNotMatch(text, /reported receipt/);
    // The legacy build predates the elderly or disabled rule.
    assert.match(peSnapShelter(peOverlayInfo(versions)), /only in states that always grant it$/);
    assert.doesNotMatch(text, /elderly or disabled/);
  }
});

test("a full take-up published set says so", () => {
  const full = {
    policyengine_overlays: { ...PUBLISHED.policyengine_overlays, transfer_mode: "full", transfer_takeup: "full take-up (PolicyEngine US default)" },
  };
  assert.equal(peTransferOptionLabel(peOverlayInfo(full)), "PolicyEngine US (2024–2025, full take-up)");
});

test("unpublished and unrecognized overlays claim no mode", () => {
  const unpublished = {
    policyengine_overlays: { status: "unpublished", overlays_read: PUBLISHED.policyengine_overlays },
  };
  const info = peOverlayInfo(unpublished);
  assert.equal(info.unpublished, true);
  assert.match(peTransferOptionLabel(info), /reported receipt, unpublished/);
  assert.match(peTransferMethod(info, "x"), /unpublished/);

  const unknown = { policyengine_overlays: { status: "legacy", recognized: false, label: null } };
  const text = allLabels(unknown);
  assert.match(text, /take-up not recorded/);
  assert.match(text, /school meal scope not recorded/);
  assert.match(text, /income splits not recorded/);
  assert.match(text, /do not record where PolicyEngine US grants it/);
  assert.doesNotMatch(text, /full take-up|reported receipt|90\/10|elderly or disabled|always grant it/);
});

test("components take PolicyEngine US take-up, meal, split and shelter text from peOverlay.js", () => {
  for (const rel of ["../App.jsx", "../components/Wizard.jsx"]) {
    const src = readFileSync(new URL(rel, import.meta.url), "utf8");
    assert.doesNotMatch(src, /full take-up/, rel);
    assert.doesNotMatch(src, /90\/10/, rel);
    assert.doesNotMatch(src, /always-SUA|counts only the utility allowance|utility allowance in/, rel);
    assert.match(src, /peOverlayInfo\(/, rel);
    assert.match(src, /peSnapShelter\(peInfo\)/, rel);
  }
});
