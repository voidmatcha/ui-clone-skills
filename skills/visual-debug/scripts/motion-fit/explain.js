import { playback } from "./playback.js";
import { recordedClock } from "./readback.js";

const nonnegative = (n) => Number.isFinite(n) && n >= 0;
const count = (n) => Number.isSafeInteger(n) && n > 0;

// Serialized reports can retain success labels after losing the underlying
// observations. Cross-check the evidence that the fit actually retains.
function recheck(fit, reasons) {
  const { validation, holdout, maxErrorPx, acquisition } = fit;
  let contradicted = false;
  if (!nonnegative(maxErrorPx)) reasons.add("budget-invalid");
  function score(data, prefix) {
    if (
      !count(data?.sampleCount) ||
      !nonnegative(data?.maxErrorPx) ||
      !nonnegative(data?.rmsePx)
    ) {
      reasons.add(prefix + "-evidence-incomplete");
    } else if (data.maxErrorPx > maxErrorPx || data.rmsePx > maxErrorPx) {
      reasons.add(prefix + "-over-budget");
      contradicted = true;
    }
  }
  function checkValidation(data, prefix) {
    if (data?.status !== "stable") return;
    const label = prefix + "validation";
    score(data, label);
    const folds = data.folds;
    if (
      !Array.isArray(folds) ||
      folds.length !== 3 ||
      ![0, 1, 2].every(
        (i) => folds[i]?.phase === i && count(folds[i].sampleCount),
      ) ||
      folds.reduce((n, f) => n + f.sampleCount, 0) !== data.sampleCount ||
      data.sampleCount !== fit.sampleCount - 2
    ) {
      reasons.add(label + "-folds-incomplete");
    } else {
      for (const fold of folds) score(fold, label);
    }
    if (
      data.prediction?.overBudget !== 0 ||
      data.prediction?.status !== "within-budget"
    ) {
      reasons.add(prefix + "prediction-unverified");
      if (
        data.prediction?.overBudget > 0 ||
        data.prediction?.status === "over-budget"
      )
        contradicted = true;
    }
    if (data.partial || !Array.isArray(data.reasons) || data.reasons.length)
      reasons.add(label + "-inconsistent");
  }
  checkValidation(validation, "");
  checkValidation(fit.sourceTiming?.validation, "source-");
  if (holdout?.status === "within-budget") {
    score(holdout.comparison, "holdout");
    if (
      holdout.intervalCount !== fit.sampleCount - 1 ||
      holdout.comparison?.sampleCount < holdout.intervalCount
    )
      reasons.add("holdout-coverage-incomplete");
  }
  if (acquisition?.status === "separated") {
    const readings = acquisition.readings;
    if (
      !Array.isArray(readings) ||
      readings.length !==
        fit.sampleCount + (holdout?.comparison?.sampleCount ?? 0) ||
      !readings.every((r) => nonnegative(r?.ms) && nonnegative(r?.readbackMs))
    ) {
      reasons.add("clock-evidence-incomplete");
    } else {
      try {
        if (recordedClock(readings)?.status !== "separated")
          reasons.add("clock-unverified");
      } catch {
        reasons.add("clock-conflict");
        contradicted = true;
      }
    }
  }
  return contradicted;
}

// Summarize recorded evidence without assigning a probability to an estimate.
// Supported observations never establish motion between samples or clone fidelity.
export function explainFit(fit) {
  if (
    !fit ||
    typeof fit !== "object" ||
    Array.isArray(fit) ||
    fit.diagnosticOnly !== true ||
    fit.acceptanceEligible !== false ||
    !fit.validation ||
    typeof fit.validation !== "object"
  )
    throw new TypeError("Expected a diagnostic fitMotion result");
  const reasons = new Set();
  const validation = fit.validation;
  const holdout = fit.holdout;
  let contradicted = recheck(fit, reasons);
  if (!fit.selected) reasons.add("no-fit");
  else {
    try {
      playback(fit);
    } catch {
      reasons.add("selected-model-invalid-or-missing");
    }
  }
  if (validation.status !== "stable")
    reasons.add("validation-" + (validation.status || "unknown"));
  if (
    validation.status === "unstable" ||
    validation.prediction?.status === "over-budget"
  )
    contradicted = true;
  if (validation.prediction?.status !== "within-budget")
    reasons.add("prediction-unverified");
  for (const reason of validation.reasons ?? []) reasons.add(reason);
  if (validation.partial) reasons.add("partial-validation");
  if (!holdout) reasons.add("holdout-missing");
  else {
    if (holdout.status !== "within-budget")
      reasons.add("holdout-" + (holdout.status || "unknown"));
    if (holdout.status === "over-budget") contradicted = true;
    if (holdout.scheduleChecked !== true)
      reasons.add("holdout-schedule-unchecked");
    if (
      !(holdout.intervalCount > 0) ||
      holdout.coveredIntervals !== holdout.intervalCount ||
      holdout.firstUncoveredMs !== null
    )
      reasons.add("holdout-coverage-incomplete");
    if (holdout.gaps?.overLimit) reasons.add("holdout-sampling-gap");
  }
  if (fit.acquisition?.status !== "separated")
    reasons.add("clock-" + (fit.acquisition?.status || "unverified"));
  if (fit.acquisition?.status === "conflict") contradicted = true;
  if (
    fit.stepClockAmbiguity?.length ||
    fit.sourceTiming?.stepClockAmbiguity?.length
  )
    reasons.add("step-clock-ambiguity");
  if (
    fit.sourceTiming &&
    (fit.sourceTiming.validation?.status !== "stable" ||
      fit.sourceTiming.validation?.prediction?.status !== "within-budget")
  )
    reasons.add("source-timing-unverified");
  if (fit.sourceTiming !== undefined) {
    const timing = fit.sourceTiming;
    const times = (rows) =>
      Array.isArray(rows) &&
      rows.length <= 129 &&
      Array.from(rows).every(
        (ms, i) => nonnegative(ms) && (!i || rows[i - 1] < ms),
      );
    if (
      !timing ||
      typeof timing !== "object" ||
      Array.isArray(timing) ||
      !times(timing.missingTimesMs) ||
      !times(timing.unresolvedTimesMs) ||
      !timing.unresolvedTimesMs.every((ms) =>
        timing.missingTimesMs.includes(ms),
      )
    )
      reasons.add("source-timing-evidence-incomplete");
    if (
      Array.isArray(timing?.unresolvedTimesMs) &&
      timing.unresolvedTimesMs.length
    )
      reasons.add("source-timing-unresolved");
    else if (timing?.missingTimesMs?.length)
      reasons.add("source-position-unobserved");
  }
  const selected =
    fit.selected === "segments" ? fit.segments : fit[fit.selected];
  if (selected?.status === "ambiguous") reasons.add("model-ambiguous");
  const status = !fit.selected
    ? "no-fit"
    : contradicted
      ? "contradicted"
      : reasons.size
        ? "unverified"
        : "supported-observations";
  return {
    diagnosticOnly: true,
    acceptanceEligible: false,
    status,
    reasons: [...reasons],
    limitations: [
      "between-sample-motion-unverified",
      "clone-fidelity-unverified",
    ],
  };
}
