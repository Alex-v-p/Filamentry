import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { SessionCache } from '../../../core/data/session-cache';
import { DemoState } from '../../../core/demo/demo-state';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { TrackedSave } from '../../../core/saves/tracked-save';

export type Demo = components['schemas']['DemoOut'];

/** How often the progress is asked while the demo data loads. */
const FOLLOW_EVERY_MS = 1_500;

const DIDNT_ARRIVE = 'The request didn’t reach the server. Your own things are unchanged.';

/**
 * - `asking`: the request to load is on its way.
 * - `no_answer`: nobody knows whether it arrived; it is looked up by its key.
 * - `loading`: the server is loading, also when nobody watches.
 */
export type LoadPhase = 'idle' | 'asking' | 'no_answer' | 'loading' | 'loaded' | 'failed';

/**
 * Loading the demo data, for as long as the app is open: the window that shows it can be closed
 * and opened again (docs/design/D9.md, "Loading"). The server does the work and is only asked.
 */
@Injectable({ providedIn: 'root' })
export class DemoData {
  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly cache = inject(SessionCache);

  private readonly strip = inject(DemoState);

  private readonly answer = signal<Demo | null>(null);

  private readonly currentPhase = signal<LoadPhase>('idle');

  private readonly reason = signal<string | null>(null);

  private save: TrackedSave<Demo> | null = null;

  /** Who waits for the end of the loading, such as a window that was closed meanwhile. */
  private waiting: (() => void)[] = [];

  private timer: ReturnType<typeof setTimeout> | undefined;

  /** What the server said last; null until it was asked. */
  readonly demo = this.answer.asReadonly();

  readonly phase = this.currentPhase.asReadonly();

  /** Why it didn't load. */
  readonly problem = this.reason.asReadonly();

  readonly isBusy = computed(() => ['asking', 'no_answer', 'loading'].includes(this.phase()));

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.timer));
  }

  /** Reads how it is now. Loading that somebody else started is followed. */
  async read(): Promise<Demo | null> {
    try {
      this.take(await firstValueFrom(this.api.get('/api/v1/demo')));
    } catch {
      // The page that asks shows what it knows; the bar tells of a lost connection.
    }

    return this.answer();
  }

  /** Asks the server to load it. Pressed twice it is asked once. */
  async load(): Promise<void> {
    if (this.isBusy()) {
      return;
    }

    this.reason.set(null);
    this.currentPhase.set('asking');

    const save = this.pending.start<Demo>({
      send: (idempotencyKey) => this.api.post('/api/v1/demo/load', { idempotencyKey }),
    });

    this.save = save;

    if (!(await save.send()) && !save.isForgotten) {
      this.currentPhase.set('no_answer');
    }

    const end = await save.ended;

    this.save = null;

    if (end.kind === 'done') {
      this.follow();
    } else if (end.kind === 'refused' && end.problem.code === 'demo_already_loaded') {
      await this.read();
      this.finishLoading();
    } else {
      this.fail(end.kind === 'refused' ? end.problem.detail : DIDNT_ARRIVE);
    }
  }

  /** "Check again" after no answer. */
  async checkAgain(): Promise<void> {
    if (this.save) {
      await this.pending.lookUp(this.save);
    }
  }

  /** Follows what the server is loading already, as after the first setup. */
  follow(): void {
    this.currentPhase.set('loading');
    void this.ask();
  }

  /** Resolves when it is loaded or didn't load; at once when nothing is loading. */
  whenSettled(): Promise<void> {
    return this.isBusy() ? new Promise((resolve) => this.waiting.push(resolve)) : Promise.resolve();
  }

  /** Everything on screen can be about the samples, so all of it is read anew. */
  refreshEverything(): void {
    this.strip.refresh();
    this.cache.clear();
    this.cache.restore();
  }

  private async ask(): Promise<void> {
    clearTimeout(this.timer);

    try {
      this.take(await firstValueFrom(this.api.get('/api/v1/demo')));
    } catch (error) {
      if (ApiProblem.from(error).code === 'not_signed_in') {
        this.currentPhase.set('idle');
        return;
      }
    }

    if (this.phase() === 'loading') {
      this.timer = setTimeout(() => void this.ask(), FOLLOW_EVERY_MS);
    }
  }

  private take(demo: Demo): void {
    this.answer.set(demo);

    if (demo.state === 'loading') {
      if (this.phase() !== 'loading') {
        this.follow();
      }
    } else if (this.phase() === 'loading') {
      if (demo.state === 'loaded') {
        this.finishLoading();
      } else {
        this.fail(demo.problem ?? DIDNT_ARRIVE);
      }
    }
  }

  private finishLoading(): void {
    this.currentPhase.set('loaded');
    this.refreshEverything();
    this.tellWhoWaits();
  }

  private fail(reason: string): void {
    this.reason.set(reason);
    this.currentPhase.set('failed');
    this.tellWhoWaits();
  }

  private tellWhoWaits(): void {
    this.waiting.splice(0).forEach((resolve) => resolve());
  }

  /** The demo data is gone: the next load starts from nothing. */
  removed(demo: Demo | null): void {
    this.answer.set(demo);
    this.currentPhase.set('idle');
    this.refreshEverything();
  }
}
