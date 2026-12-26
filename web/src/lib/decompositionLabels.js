/**
 * A label from summary.json's OPM to SPM decompositions, as the page prints it.
 * The credits line also counts the 2020 stimulus payments, and Census keeps
 * "official" for the OPM. povcalc/decompose.py writes these words now, so the
 * next build of summary.json carries them itself.
 */
export const decompositionLabel = (label) =>
  label.replace("2021 EIP/CDCC", "2020-21 EIP/CDCC").replace("Official SPM", "SPM");
