import { computed, signal } from '@angular/core';
import { Observable, Subscription } from 'rxjs';

import { ApiProblem } from '../../core/api/problem';
import { randomId } from '../../core/api/random-id';

export type SendEvent<Result> =
  { kind: 'progress'; loaded: number } | { kind: 'done'; result: Result };

export interface Upload {
  file: File;

  /** One per file, kept for every attempt, so a repeat never makes a second import. */
  key: string;

  /** One per member. It survives a new request key after a refusal. */
  itemId: string;

  /** One per selection. */
  dropId: string;

  expectedCount: number;
  device?: 'phone' | 'computer';
}

export type UploadState = 'waiting' | 'uploading' | 'retrying' | 'stopped' | 'done';

export interface UploadItem<Result> extends Upload {
  id: number;
  state: UploadState;
  loaded: number;
  attempts: number;
  retryInSeconds: number | null;
  problem: ApiProblem | null;
  result: Result | null;
}

/** The waits after a lost connection (docs/design/D3.md, "Lost connection"). */
export const RETRY_AFTER_S = [5, 10, 20, 40, 60];

/**
 * Sends files in drop order, `atOnce` at a time. A file leaves the list only when the owner takes
 * it out; every other end is shown with its reason.
 */
export class UploadQueue<Result> {
  private readonly list = signal<readonly UploadItem<Result>[]>([]);

  private readonly requests = new Map<number, Subscription>();

  private readonly timers = new Map<number, ReturnType<typeof setTimeout>>();

  private nextId = 1;

  private pumping = false;

  readonly items = this.list.asReadonly();

  /** Something isn't on the server yet, so leaving would lose it. */
  readonly isSending = computed(() =>
    this.list().some((item) => ['waiting', 'uploading', 'retrying'].includes(item.state)),
  );

  constructor(
    private readonly send: (upload: Upload) => Observable<SendEvent<Result>>,
    private readonly atOnce: () => number = () => 1,
  ) {}

  add(files: readonly File[], device?: Upload['device']): string | null {
    if (files.length === 0) {
      return null;
    }

    const dropId = randomId();
    this.enqueue(files, dropId, device);

    return dropId;
  }

  /** Stops this file and takes it out of the list. */
  remove(id: number): void {
    this.stop(id);
    this.list.update((all) => all.filter((item) => item.id !== id));
    this.startNext();
  }

  /** Also for "Try now": from the start of the file, with the same key. */
  retry(id: number, renewKey = false): void {
    this.stop(id);
    this.change(id, {
      ...(renewKey ? { key: randomId() } : {}),
      state: 'waiting',
      attempts: 0,
      problem: null,
      retryInSeconds: null,
    });
    this.startNext();
  }

  /** The newer answer of the server about a file that arrived. */
  setResult(id: number, result: Result): void {
    this.change(id, { result });
  }

  destroy(): void {
    for (const item of this.list()) {
      this.stop(item.id);
    }
  }

  clear(): void {
    this.destroy();
    this.list.set([]);
  }

  private enqueue(files: readonly File[], dropId: string, device?: Upload['device']): void {
    const added = files.map<UploadItem<Result>>((file) => ({
      id: this.nextId++,
      file,
      key: randomId(),
      itemId: randomId(),
      dropId,
      expectedCount: files.length,
      device,
      state: 'waiting',
      loaded: 0,
      attempts: 0,
      retryInSeconds: null,
      problem: null,
      result: null,
    }));

    this.list.update((all) => [...all, ...added]);
    this.startNext();
  }

  private startNext(): void {
    if (this.pumping) {
      return;
    }

    this.pumping = true;

    try {
      // A file between two attempts keeps its place, so the drop order stays.
      const active = () =>
        this.list().filter((item) => item.state === 'uploading' || item.state === 'retrying')
          .length;

      while (active() < this.atOnce()) {
        const next = this.list().find((item) => item.state === 'waiting');

        if (!next) {
          break;
        }

        this.start(next.id);
      }
    } finally {
      this.pumping = false;
    }
  }

  private start(id: number): void {
    const item = this.find(id);

    if (!item) {
      return;
    }

    this.change(id, { state: 'uploading', loaded: 0, retryInSeconds: null });

    const request = new Subscription();

    this.requests.set(id, request);
    request.add(
      this.send(item).subscribe({
        next: (event) => {
          if (event.kind === 'progress') {
            this.change(id, { loaded: event.loaded });
            return;
          }

          this.requests.delete(id);
          request.unsubscribe();
          this.change(id, { state: 'done', result: event.result, problem: null });
          this.startNext();
        },
        error: (error: unknown) => this.failed(id, ApiProblem.from(error)),
      }),
    );
  }

  private failed(id: number, problem: ApiProblem): void {
    this.requests.delete(id);

    const attempts = this.find(id)?.attempts ?? 0;
    const wait = problem.isConnectionProblem ? RETRY_AFTER_S[attempts] : undefined;

    if (wait === undefined) {
      this.change(id, { state: 'stopped', problem, retryInSeconds: null });
    } else {
      this.change(id, {
        state: 'retrying',
        attempts: attempts + 1,
        problem,
        retryInSeconds: wait,
      });
      this.countDown(id, wait);
    }

    this.startNext();
  }

  private countDown(id: number, seconds: number): void {
    this.timers.set(
      id,
      setTimeout(() => {
        if (seconds > 1) {
          this.change(id, { retryInSeconds: seconds - 1 });
          this.countDown(id, seconds - 1);
        } else {
          this.start(id);
        }
      }, 1000),
    );
  }

  private stop(id: number): void {
    this.requests.get(id)?.unsubscribe();
    this.requests.delete(id);
    clearTimeout(this.timers.get(id));
    this.timers.delete(id);
  }

  private find(id: number): UploadItem<Result> | undefined {
    return this.list().find((item) => item.id === id);
  }

  private change(id: number, changes: Partial<UploadItem<Result>>): void {
    this.list.update((all) => all.map((item) => (item.id === id ? { ...item, ...changes } : item)));
  }
}
