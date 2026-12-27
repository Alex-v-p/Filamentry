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

  /** One per drop. */
  dropId: string;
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

export const MOST_PER_DROP = 100;

/**
 * Sends files in drop order, `atOnce` at a time. A file leaves the list only when the owner takes
 * it out; every other end is shown with its reason.
 */
export class UploadQueue<Result> {
  private readonly list = signal<readonly UploadItem<Result>[]>([]);

  private readonly leftOver = signal<readonly File[]>([]);

  private readonly requests = new Map<number, Subscription>();

  private readonly timers = new Map<number, ReturnType<typeof setTimeout>>();

  private nextId = 1;

  private dropId = '';

  readonly items = this.list.asReadonly();

  /** Files of a drop that didn't fit in one go: "Add the next 100". */
  readonly held = this.leftOver.asReadonly();

  /** Something isn't on the server yet, so leaving would lose it. */
  readonly isSending = computed(() =>
    this.list().some((item) => ['waiting', 'uploading', 'retrying'].includes(item.state)),
  );

  constructor(
    private readonly send: (upload: Upload) => Observable<SendEvent<Result>>,
    private readonly atOnce: () => number = () => 1,
  ) {}

  add(files: readonly File[]): void {
    if (files.length === 0) {
      return;
    }

    this.dropId = randomId();
    this.enqueue(files.slice(0, MOST_PER_DROP));
    this.leftOver.set(files.slice(MOST_PER_DROP));
  }

  addHeld(): void {
    const held = this.leftOver();

    this.enqueue(held.slice(0, MOST_PER_DROP));
    this.leftOver.set(held.slice(MOST_PER_DROP));
  }

  /** Stops this file and takes it out of the list. */
  remove(id: number): void {
    this.stop(id);
    this.list.update((all) => all.filter((item) => item.id !== id));
    this.startNext();
  }

  /** Also for "Try now": from the start of the file, with the same key. */
  retry(id: number): void {
    this.stop(id);
    this.change(id, { state: 'waiting', attempts: 0, problem: null, retryInSeconds: null });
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

  private enqueue(files: readonly File[]): void {
    const added = files.map<UploadItem<Result>>((file) => ({
      id: this.nextId++,
      file,
      key: randomId(),
      dropId: this.dropId,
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
    // A file between two attempts keeps its place, so the drop order stays.
    let free =
      this.atOnce() -
      this.list().filter((item) => item.state === 'uploading' || item.state === 'retrying').length;

    for (const item of this.list()) {
      if (free <= 0) {
        return;
      }

      if (item.state === 'waiting') {
        free--;
        this.start(item.id);
      }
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
