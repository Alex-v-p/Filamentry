import { Signal, computed, inject, untracked } from '@angular/core';

import { CLOCK_TOLERANCE_S } from '../format/age';
import { Clock } from '../format/clock';
import { parseInstant } from '../format/instant';
import { ServerClock } from '../format/server-clock';

export type SignalState =
  'fresh' | 'stale' | 'unknown' | 'unavailable' | 'unsupported' | 'permission_denied';

/** One live value as the API sends it. */
export interface Reading<Value> {
  state: SignalState;
  value?: Value | null;
  observed_at?: string | null;
  provenance?: string | null;
}

export interface Thresholds {
  staleAfterS: number;
  unavailableAfterS: number;
}

export const TELEMETRY_THRESHOLDS: Thresholds = { staleAfterS: 30, unavailableAfterS: 120 };

export const CAMERA_THRESHOLDS: Thresholds = { staleAfterS: 10, unavailableAfterS: 60 };

export interface AgedReading<Value> {
  state: SignalState;
  /** `stale` and `unavailable` keep the last value; only show it as "last known". */
  value: Value | null;
  observedAt: string | null;
  provenance: string | null;
  isLive: boolean;
}

const RANK: Partial<Record<SignalState, number>> = { fresh: 0, stale: 1, unavailable: 2 };

/**
 * Seconds since something was true. The longer of two measures counts: the server's time stamp
 * and the time this browser has had it, so a wrong clock cannot make a frozen page look live.
 * `serverOffsetMs` corrects this device's clock for the comparison with the server's stamp.
 * `null` when the stamp is missing or lies in the future.
 */
export function ageOf(
  observedAt: string | null | undefined,
  receivedAtMs: number,
  nowMs: number,
  serverOffsetMs = 0,
): number | null {
  const observed = parseInstant(observedAt);
  const serverNowMs = nowMs + serverOffsetMs;

  if (observed === null || (serverNowMs - observed) / 1000 < -CLOCK_TOLERANCE_S) {
    return null;
  }

  return Math.max(0, serverNowMs - observed, nowMs - receivedAtMs) / 1000;
}

/** The server decides the state; the browser can only make it worse as time passes. */
export function ageReading<Value>(
  reading: Reading<Value> | null | undefined,
  receivedAtMs: number,
  nowMs: number,
  thresholds: Thresholds,
  serverOffsetMs = 0,
): AgedReading<Value> {
  const observedAt = reading?.observed_at ?? null;
  const provenance = reading?.provenance ?? null;
  let state: SignalState = reading?.state ?? 'unknown';
  let value = reading?.value ?? null;

  if (RANK[state] !== undefined) {
    const age = ageOf(observedAt, receivedAtMs, nowMs, serverOffsetMs);
    const isFuture = age === null && parseInstant(observedAt) !== null;

    if (age === null) {
      // Without a usable time nobody can say that it is still true.
      if (state === 'fresh') {
        state = isFuture ? 'stale' : 'unknown';
        value = isFuture ? value : null;
      }
    } else if (age > thresholds.unavailableAfterS) {
      state = 'unavailable';
    } else if (age > thresholds.staleAfterS && state === 'fresh') {
      state = 'stale';
    }
  } else if (state === 'unknown') {
    value = null;
  }

  return { state, value, observedAt, provenance, isLive: state === 'fresh' };
}

/** A reading that ages by itself. Call in an injection context. */
export function agedReading<Value>(
  source: () => Reading<Value> | null | undefined,
  thresholds: Thresholds,
): Signal<AgedReading<Value>> {
  const clock = inject(Clock);
  const serverClock = inject(ServerClock);

  // Runs again only for a new reading, so the receipt time does not move with the clock.
  const received = computed(() => ({ reading: source(), at: untracked(() => Date.now()) }));

  return computed(() => {
    const { reading, at } = received();

    return ageReading(reading, at, clock.now(), thresholds, serverClock.offsetMs());
  });
}
