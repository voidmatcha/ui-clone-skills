export type CaptureObservation = {
  sampledAtMs: number | null;
  status: 'clear' | 'blocked' | 'inconclusive';
  reasons: string[];
  metrics: null | {
    nodes: number;
    activeAnimations: number;
    infiniteAnimations: number;
    pendingImages: number;
    failedImages: number;
  };
};
export type CaptureDiagnostic = CaptureObservation & {
  schemaVersion: 1;
  diagnosticOnly: true;
  acceptanceEligible: false;
};
export interface CapturePage {
  evaluate(read: (selector: string) => CaptureObservation, selector: string): Promise<CaptureObservation>;
}
export declare function inspectCapture(
  page: CapturePage,
  options: { selector: string; timeoutMs?: number },
): Promise<CaptureDiagnostic>;

/** All observations must use one clock and one time origin, in milliseconds. */
export declare function inspectCaptureTiming(options: {
  requestedMs: number | null;
  beforeMs: number | null;
  afterMs: number | null;
  earlyMs: number;
  lateMs: number;
}): {
  schemaVersion: 1;
  diagnosticOnly: true;
  acceptanceEligible: false;
  status: 'within-window' | 'outside-window' | 'inconclusive';
  reasons: ('early-start' | 'late-start' | 'late-finish' | 'invalid-clock')[];
  startOffsetMs: number | null;
  finishOffsetMs: number | null;
  durationMs: number | null;
};
