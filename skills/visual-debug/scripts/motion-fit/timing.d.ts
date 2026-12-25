export type TimingSide = 'ref' | 'repeat' | 'impl';
export type TimingPair = 'ref-repeat' | 'ref-impl' | 'repeat-impl';
export type TimingPlan = {
  targetsMs: readonly number[];
  maxGapMs: number;
  /** A full turn in the subject's units. Omit for nonperiodic motion. */
  period?: number;
  /** Absolute units, units per second and total units traveled. */
  limits: { position: number; speed: number; path: number };
} & ({ clock: 'input'; inputEvent?: string } | { clock: 'wall'; wallDriftMs: number });

export interface TimedVisit {
  id: string;
  subjectKey: string;
  width: number;
  height: number;
  unit: string;
  incomplete?: boolean;
  /** Required on the input clock. */
  inputMs?: number;
  /** Trusted event label on the elapsed page clock. */
  inputEvent?: string;
  frames: readonly {
    ms: number;
    /** Required on the wall clock. */
    wallMs?: number;
    value: number | null;
    gapBefore?: boolean;
    incomplete?: boolean;
    reason?: string | null;
  }[];
}

type Diagnostic = { diagnosticOnly: true; acceptanceEligible: false };
type Observation = { value: number; bracketMs: [number, number] };
type Receipt = Partial<Omit<TimedVisit, 'frames' | 'incomplete'>> & {
  frameCount?: number;
  firstFrameOffsetMs?: number;
} & (
    | { issue: string; points?: never; intervals?: never }
    | {
        issue?: never;
        points: (
          | (Observation & { first: number; last: number; issue?: never })
          | { issue: string; bracketMs?: [number, number] }
        )[];
        intervals: (
          { path: number; speed: number; issue?: never } | { issue: string; gapMs?: [number, number] }
        )[];
      }
  );
export type ScheduledErrors = {
  planned: number;
  observed: number;
  errors: (number | null)[];
  maximum: number | null;
  exceeded: number;
};
export type TimingComparison = Record<'position' | 'speed' | 'path', ScheduledErrors> & {
  issue?: string;
  /** All compared positions, including scheduled targets. Direct means both clocks have an exact reading. */
  positionEvidence: Record<
    'direct' | 'interpolated',
    {
      compared: number;
      exceeded: number;
      maximum: number | null;
      worstMs: number | null;
    }
  >;
  /** Union of measured instants strictly between targets in valid intervals. */
  interior: {
    compared: number;
    bothObserved: number;
    leftInterpolated: number;
    rightInterpolated: number;
    skippedIntervals: number;
    maximum: number | null;
    exceeded: number;
    issue?: string;
    worst: { ms: number; interval: number; left: Observation; right: Observation } | null;
  };
};
export type TimedMotionReport = Diagnostic & {
  status: 'unresolved' | 'reference-variable' | 'different' | 'within-limits';
  plan: TimingPlan;
  samples: Record<TimingSide, Receipt>;
  pairs: Record<TimingPair, TimingComparison>;
  stationary: TimingSide[];
};
/** Compare three independent recordings on a declared clock. Invalid plans throw. */
export function compareTimedMotion(
  visits: Partial<Record<TimingSide, TimedVisit | null>>,
  plan: TimingPlan,
): TimedMotionReport;

export interface TimingReadRequest {
  ms: number;
  /** Largest absolute position error above the declared limit, or zero for sparse coverage. */
  excess: number;
  evidence: { pair: TimingPair; missing: TimingSide; bracketMs: [number, number]; excess: number }[];
}
export type TimingReads = Diagnostic & {
  status: 'requested' | 'not-requested' | 'blocked';
  report: TimedMotionReport;
  requests: TimingReadRequest[];
  truncated: boolean;
  /** Pair intervals without any exact simultaneous observations, including boundaries. */
  sparseIntervals: number;
};
/** Advise fresh measurements. Preserve the input plan and original comparison. */
export function planTimingReads(
  visits: Partial<Record<TimingSide, TimedVisit | null>>,
  plan: TimingPlan,
  options?: { maxExtraTimes?: number; reservedTimesMs?: readonly number[]; reservedMarginMs?: number },
): TimingReads;

export type ExitReport = Diagnostic & {
  status: 'unresolved' | 'different' | 'one-way';
  planned: number;
  observed: number;
  missing: string[];
  remaining: string[];
  reentered: { ms: number; key: string }[];
  issues: (string | { ms: number; key?: string; reason: string })[];
  bracketMs?: [number, number];
};
/** Inspect stable outgoing identities for unexpected reentry, independent of order. */
export function inspectExit(
  frames: readonly {
    ms: number;
    present: readonly string[] | null;
    gapBefore?: boolean;
    incomplete?: boolean;
  }[],
  window: { ids: readonly string[]; fromMs: number; toMs: number; maxGapMs: number },
): ExitReport;
