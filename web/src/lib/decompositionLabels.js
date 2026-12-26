/**
 * A label from summary.json's decompositions and element effects, as the page prints it.
 * The credits line also counts the 2020 stimulus payments (EIP), the child and
 * dependent care credit (CDCC) was refundable only in 2021, and Census keeps
 * "official" for the OPM. povcalc/decompose.py writes these words now, so the
 * next build of summary.json carries them itself.
 */
export const decompositionLabel = (label) =>
  label.replace(/(2020-21|2021) EIP\/CDCC/, "2020-21 EIP, 2021 CDCC").replace("Official SPM", "SPM");
