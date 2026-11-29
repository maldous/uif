// Keep an in-flight slot until the original reads and their cancellation settle.
export function boundedEvidenceReader(maximumDeadlineMs, maximumConcurrent = 4) {
  let inFlight = 0;
  return async (request, ctx, deadlineMs, refuse, read) => {
    if (inFlight >= maximumConcurrent) return refuse.saturated();
    if (!Number.isSafeInteger(deadlineMs) || deadlineMs < 1 || deadlineMs > maximumDeadlineMs)
      return refuse.unbound();
    if (request.signal.aborted) return refuse.deadline();

    inFlight++;
    const controller = new AbortController();
    const abort = () => controller.abort();
    const cleanups = [];
    const interrupted = new Promise((resolve) => {
      controller.signal.addEventListener('abort', () => resolve(refuse.deadline()), { once: true });
    });
    const timer = setTimeout(abort, deadlineMs);
    request.signal.addEventListener('abort', abort, { once: true });
    const work = read(controller.signal, cleanups)
      .catch(refuse.unavailable);
    // Nothing awaits a potentially stalled cancellation on the response path.
    const settled = work.then(async () => {
      await Promise.all(cleanups);
      inFlight--;
    });
    // Keep cleanup alive when the platform allows; it never gates the reply.
    ctx?.waitUntil(settled);
    try {
      return await Promise.race([work, interrupted]);
    } finally {
      clearTimeout(timer);
      request.signal.removeEventListener('abort', abort);
    }
  };
}

export function trackCancel(operation, cleanups) {
  try {
    cleanups.push(Promise.resolve(operation()).catch(() => {}));
  } catch {
    // Synchronous cancellation failure is already terminal for this reader.
  }
}
export async function boundedRead(stream, limit, signal, cleanups) {
  signal.throwIfAborted();
  if (!stream) throw new Error('body absent');
  const reader = stream.getReader();
  const cancel = () => trackCancel(() => reader.cancel(), cleanups);
  signal.addEventListener('abort', cancel, { once: true });
  const result = new Uint8Array(limit);
  let used = 0;
  try {
    for (;;) {
      signal.throwIfAborted();
      const { done, value } = await reader.read();
      signal.throwIfAborted();
      if (done) return result.slice(0, used);
      if (!(value instanceof Uint8Array) || value.byteLength === 0 || value.byteLength > limit - used) {
        cancel();
        throw new Error('body limit');
      }
      result.set(value, used);
      used += value.byteLength;
    }
  } finally {
    signal.removeEventListener('abort', cancel);
    reader.releaseLock();
  }
}
