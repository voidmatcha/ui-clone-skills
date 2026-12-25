// Copy this file next to the consumer's tests so the package stays optional.
export async function attachAfterFailure(page, testInfo, selector) {
  const { status, expectedStatus } = testInfo;
  if (status === expectedStatus || !['failed', 'timedOut'].includes(status)) return;

  let observation;
  try {
    const { inspectCapture } = await import('capture-ready');
    observation = await inspectCapture(page, { selector, timeoutMs: 250 });
  } catch {
    observation = {
      schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false,
      status: 'inconclusive', reasons: ['optional-diagnostic-unavailable'],
      sampledAtMs: null, metrics: null,
    };
  }

  try {
    await testInfo.attach('after-failure-capture', {
      body: JSON.stringify(observation),
      contentType: 'application/json',
    });
  } catch {
    // A closed reporter must not replace the original assertion failure.
  }
}
