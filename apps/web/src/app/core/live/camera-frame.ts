import { DOCUMENT } from '@angular/common';
import { HttpClient, HttpResponse } from '@angular/common/http';
import { DestroyRef, Signal, computed, inject, signal } from '@angular/core';

import { ApiProblem } from '../api/problem';
import { Poller } from '../data/poller';
import { SessionCache } from '../data/session-cache';
import { Clock } from '../format/clock';
import { parseInstant } from '../format/instant';
import { ServerClock } from '../format/server-clock';
import { CAMERA_THRESHOLDS, ageOf } from './reading';

/** Identical pictures for this long mean that the camera may be frozen. */
export const FROZEN_AFTER_S = 30;

const FRAME_INTERVAL_MS = 3000;

/**
 * Only `live` may look live. `stalled`, `may_be_frozen` and `unavailable` can still have a
 * picture, to be shown as "last frame at ..., not live".
 */
export type CameraStatus =
  | 'off'
  | 'connecting'
  | 'live'
  | 'stalled'
  | 'may_be_frozen'
  | 'unavailable'
  | 'unsupported'
  | 'permission_denied';

interface Frame {
  url: string;
  /** The server's receipt time, not the camera's capture time. */
  receivedAt: string | null;
  arrivedAtMs: number;
  /** Receipt time of the first of the identical pictures ending with this one. */
  unchangedSinceMs: number | null;
  bytes: Uint8Array;
}

export interface CameraFrames {
  readonly status: Signal<CameraStatus>;
  readonly frameUrl: Signal<string | null>;
  readonly receivedAt: Signal<string | null>;
  readonly problem: Signal<ApiProblem | null>;
  start(): void;
  stop(): void;
}

/**
 * Fetches still pictures one after another. Call in an injection context. `url` may read signals
 * of its component, as long as they keep their value while it watches. `clockOffsetMs` is how far
 * the clock that stamps the pictures is from this device's; the server's time when left out, the
 * recording has a clock of its own.
 */
export function createCameraFrames(
  url: string | (() => string),
  clockOffsetMs?: () => number,
): CameraFrames {
  const http = inject(HttpClient);
  const clock = inject(Clock);
  const serverClock = inject(ServerClock);
  const frame = signal<Frame | null>(null);
  const startedAt = signal<number | null>(null);
  let release: (() => void) | null = null;

  const replace = (next: Frame | null) => {
    const previous = frame();

    if (previous && previous.url !== next?.url) {
      URL.revokeObjectURL(previous.url);
    }

    frame.set(next);
  };

  const poller = new Poller<HttpResponse<ArrayBuffer>>(
    {
      load: () =>
        http.get(typeof url === 'string' ? url : url(), {
          observe: 'response',
          responseType: 'arraybuffer',
        }),
      intervalMs: FRAME_INTERVAL_MS,
      maxBackoffMs: 10_000,
      timeoutMs: CAMERA_THRESHOLDS.staleAfterS * 1000,
      isFinal: (problem) => problem.code === 'camera_unsupported' || problem.status === 403,
      onData: (response) => replace(toFrame(response, frame())),
    },
    inject(DOCUMENT),
  );

  const stop = () => {
    release?.();
    release = null;
    startedAt.set(null);
  };

  const clear = () => {
    stop();
    poller.clear();
    replace(null);
  };

  const unregister = inject(SessionCache).register(clear);

  inject(DestroyRef).onDestroy(() => {
    clear();
    unregister();
  });

  const status = computed<CameraStatus>(() => {
    const problem = poller.problem();
    const started = startedAt();
    const current = frame();
    const now = clock.now();

    if (problem?.code === 'camera_unsupported') {
      return 'unsupported';
    }

    if (problem?.status === 403) {
      return 'permission_denied';
    }

    if (started === null) {
      return 'off';
    }

    if (problem?.code === 'camera_unavailable') {
      return 'unavailable';
    }

    if (!current) {
      const waited = (now - started) / 1000;

      if (waited > CAMERA_THRESHOLDS.unavailableAfterS) {
        return 'unavailable';
      }

      return waited > CAMERA_THRESHOLDS.staleAfterS || problem ? 'stalled' : 'connecting';
    }

    const offset = clockOffsetMs?.() ?? serverClock.offsetMs();
    const age = ageOf(current.receivedAt, current.arrivedAtMs, now, offset);

    if (age === null || age > CAMERA_THRESHOLDS.staleAfterS) {
      return age !== null && age > CAMERA_THRESHOLDS.unavailableAfterS ? 'unavailable' : 'stalled';
    }

    const unchanged = current.unchangedSinceMs;
    const received = parseInstant(current.receivedAt);
    const isFrozen =
      unchanged !== null && received !== null && (received - unchanged) / 1000 >= FROZEN_AFTER_S;

    return isFrozen ? 'may_be_frozen' : 'live';
  });

  return {
    status,
    frameUrl: computed(() => frame()?.url ?? null),
    receivedAt: computed(() => frame()?.receivedAt ?? null),
    problem: poller.problem,
    start: () => {
      if (!release) {
        startedAt.set(Date.now());
        release = poller.watch();
      }
    },
    stop,
  };
}

function toFrame(response: HttpResponse<ArrayBuffer>, previous: Frame | null): Frame {
  const bytes = new Uint8Array(response.body ?? new ArrayBuffer(0));
  const receivedAt = response.headers.get('X-Received-At');
  const isSame =
    previous !== null &&
    previous.bytes.length === bytes.length &&
    previous.bytes.every((byte, index) => byte === bytes[index]);
  const type = response.headers.get('Content-Type') ?? 'image/jpeg';

  return {
    url: isSame ? previous.url : URL.createObjectURL(new Blob([bytes], { type })),
    receivedAt,
    arrivedAtMs: Date.now(),
    unchangedSinceMs: isSame ? previous.unchangedSinceMs : parseInstant(receivedAt),
    bytes,
  };
}
