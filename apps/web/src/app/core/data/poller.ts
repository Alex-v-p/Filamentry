import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { Observable, Subscription, defer, timeout } from 'rxjs';

import { ApiProblem } from '../api/problem';
import { SessionCache } from './session-cache';

export interface PollOptions<Data> {
  load: () => Observable<Data>;
  intervalMs: number;
  /** Failures double the wait, up to this. */
  maxBackoffMs?: number;
  /** A request that never answers must not stop the polling. */
  timeoutMs?: number;
  /** For failures that asking again cannot fix, such as an unsupported function. */
  isFinal?: (problem: ApiProblem) => boolean;
  onData?: (data: Data) => void;
}

/**
 * Repeats one request while somebody is watching and the page is visible. The next request is
 * only planned once the previous one ended, so a slow server never gets overlapping requests.
 */
export class Poller<Data> {
  private readonly value = signal<Data | undefined>(undefined);

  private readonly failure = signal<ApiProblem | null>(null);

  private readonly received = signal<number | null>(null);

  /** Kept after a failure: the last answer, with `updatedAt` to tell its age. */
  readonly data = this.value.asReadonly();

  readonly problem = this.failure.asReadonly();

  readonly updatedAt = this.received.asReadonly();

  private watchers = 0;

  private failures = 0;

  private timer: ReturnType<typeof setTimeout> | undefined;

  private request: Subscription | null = null;

  private readonly onVisibility = () => {
    if (this.document.visibilityState === 'hidden') {
      clearTimeout(this.timer);
    } else {
      this.refresh();
    }
  };

  constructor(
    private readonly options: PollOptions<Data>,
    private readonly document: Document,
    private readonly onIdle: () => void = () => {},
  ) {}

  /** Starts polling for the first watcher. Call the result once to stop watching. */
  watch(): () => void {
    this.watchers++;

    if (this.watchers === 1) {
      this.document.addEventListener('visibilitychange', this.onVisibility);
      this.refresh();
    }

    let isWatching = true;

    return () => {
      if (!isWatching) {
        return;
      }

      isWatching = false;
      this.watchers--;

      if (this.watchers === 0) {
        this.document.removeEventListener('visibilitychange', this.onVisibility);
        this.stopRequests();
        this.onIdle();
      }
    };
  }

  /** Asks now, unless a request is already under way or nobody is looking. */
  refresh(): void {
    if (this.request || this.watchers === 0 || this.document.visibilityState === 'hidden') {
      return;
    }

    clearTimeout(this.timer);

    const request = new Subscription();

    this.request = request;
    request.add(
      defer(this.options.load)
        .pipe(timeout(this.options.timeoutMs ?? 30_000))
        .subscribe({
          next: (data) => {
            this.value.set(data);
            this.received.set(Date.now());
            this.options.onData?.(data);
          },
          error: (error: unknown) => {
            const problem = ApiProblem.from(error);

            this.failures++;
            this.failure.set(problem);
            this.finish(this.options.isFinal?.(problem) ?? false);
          },
          complete: () => {
            this.failures = 0;
            this.failure.set(null);
            this.finish(false);
          },
        }),
    );
  }

  /** Drops the data, for signing out. Watchers get fresh data on the next round. */
  clear(): void {
    this.stopRequests();
    this.value.set(undefined);
    this.failure.set(null);
    this.received.set(null);

    if (this.watchers > 0) {
      this.schedule();
    }
  }

  private finish(isFinal: boolean): void {
    this.request = null;

    if (!isFinal) {
      this.schedule();
    }
  }

  private schedule(): void {
    const { intervalMs, maxBackoffMs = 60_000 } = this.options;
    const limit = Math.max(intervalMs, maxBackoffMs);
    const delay = Math.min(intervalMs * 2 ** this.failures, limit);

    clearTimeout(this.timer);

    if (this.watchers > 0 && this.document.visibilityState !== 'hidden') {
      this.timer = setTimeout(() => this.refresh(), delay);
    }
  }

  private stopRequests(): void {
    clearTimeout(this.timer);
    this.request?.unsubscribe();
    this.request = null;
    this.failures = 0;
  }
}

/** One poller per key, so that several parts of a page share the requests. */
@Injectable({ providedIn: 'root' })
export class Polling {
  private readonly document = inject(DOCUMENT);

  private readonly pollers = new Map<string, Poller<unknown>>();

  constructor() {
    const unregister = inject(SessionCache).register(() => {
      for (const poller of this.pollers.values()) {
        poller.clear();
      }
    });

    inject(DestroyRef).onDestroy(unregister);
  }

  /**
   * Watches until the caller is destroyed. Call in an injection context. The options of the
   * first caller of a key apply.
   */
  watch<Data>(key: string, options: PollOptions<Data>): Poller<Data> {
    let poller = this.pollers.get(key) as Poller<Data> | undefined;

    if (!poller) {
      poller = new Poller(options, this.document, () => this.pollers.delete(key));
      this.pollers.set(key, poller as Poller<unknown>);
    }

    inject(DestroyRef).onDestroy(poller.watch());

    return poller;
  }
}
