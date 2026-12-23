import { HttpClient, HttpContext, HttpContextToken } from '@angular/common/http';
import { DOCUMENT } from '@angular/common';
import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { Subscription, timeout } from 'rxjs';

export type ConnectionState = 'online' | 'offline' | 'back';

/** Marks the monitor's own request, which says nothing about the age of the data on screen. */
export const CONNECTION_PROBE = new HttpContextToken(() => false);

/** The id of the banner text that says why a button is unavailable (`aria-describedby`). */
export const OFFLINE_REASON_ID = 'offline-reason';

const RETRY_MS = 10_000;

/** Shorter than the retry, so that two silent tries stay within 30 s of the server stopping. */
const PROBE_TIMEOUT_MS = 8_000;

const BACK_ONLINE_MS = 5_000;

const MISSES_TO_BE_OFFLINE = 2;

/**
 * Whether Filamentry can be reached: docs/design/D0.md, "Offline". Every API answer and failure
 * is reported by `connectionInterceptor`; while watched, a small request every 10 s notices a
 * stopped server on pages that ask for nothing.
 */
@Injectable({ providedIn: 'root' })
export class Connection {
  private readonly document = inject(DOCUMENT);

  private readonly http = inject(HttpClient);

  private readonly current = signal<ConnectionState>('online');

  private readonly loaded = signal<number | null>(null);

  private readonly restoreCount = signal(0);

  private misses = 0;

  private probe: Subscription | null = null;

  private backTimer: ReturnType<typeof setTimeout> | undefined;

  readonly state = this.current.asReadonly();

  /** While true, buttons that save or only open a form are unavailable. */
  readonly isOffline = computed(() => this.current() === 'offline');

  /** When data last arrived, in milliseconds since 1970. */
  readonly loadedAt = this.loaded.asReadonly();

  /** Raised each time the connection comes back, so that pages can refresh in place. */
  readonly restored = this.restoreCount.asReadonly();

  constructor() {
    inject(DestroyRef).onDestroy(() => {
      clearTimeout(this.backTimer);
      this.probe?.unsubscribe();
    });
  }

  answered(isData: boolean): void {
    this.misses = 0;

    if (isData) {
      this.loaded.set(Date.now());
    }

    if (this.current() !== 'offline') {
      return;
    }

    this.current.set('back');
    this.restoreCount.update((count) => count + 1);
    this.backTimer = setTimeout(() => this.current.set('online'), BACK_ONLINE_MS);
  }

  missed(): void {
    this.misses++;

    if (this.misses >= MISSES_TO_BE_OFFLINE) {
      this.goOffline();
    }
  }

  /** The "Try now" button, and the regular tries. Nothing is asked while the tab is hidden. */
  tryNow(): void {
    if (this.probe || this.document.visibilityState === 'hidden') {
      return;
    }

    const context = new HttpContext().set(CONNECTION_PROBE, true);
    const probe = new Subscription();
    const done = () => (this.probe = null);

    this.probe = probe;
    probe.add(
      this.http
        .get('/api/v1/system/info', { context })
        .pipe(timeout(PROBE_TIMEOUT_MS))
        .subscribe({
          // The interceptor counts answers and failures; only a timeout never reaches it.
          error: (error: unknown) => {
            done();

            if ((error as Error).name === 'TimeoutError') {
              this.missed();
            }
          },
          complete: done,
        }),
    );
  }

  /** Starts the regular tries and the network events. Call the result to stop. */
  watch(): () => void {
    const window = this.document.defaultView;
    const timer = setInterval(() => this.tryNow(), RETRY_MS);
    const onOffline = () => this.goOffline();
    const onOnline = () => this.tryNow();

    window?.addEventListener('offline', onOffline);
    window?.addEventListener('online', onOnline);
    this.document.addEventListener('visibilitychange', onOnline);

    if (window?.navigator.onLine === false) {
      this.goOffline();
    }

    return () => {
      clearInterval(timer);
      window?.removeEventListener('offline', onOffline);
      window?.removeEventListener('online', onOnline);
      this.document.removeEventListener('visibilitychange', onOnline);
    };
  }

  private goOffline(): void {
    clearTimeout(this.backTimer);
    this.current.set('offline');
  }
}
