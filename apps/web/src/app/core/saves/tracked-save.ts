import { Signal, computed, signal } from '@angular/core';
import { Observable, defer, firstValueFrom } from 'rxjs';

import { ApiProblem } from '../api/problem';
import { withAnswerLimit } from './answer-limit';
import { SaveOutcome } from './save-outcomes';
import {
  KEY_REUSED,
  REQUEST_CLOSED,
  alreadySaved,
  lookedUpRefusal,
  neverArrived,
  provenRefusal,
} from './save-rules';

export interface SaveOptions<Saved> {
  /** One key for one request with one set of values; never for anything else. */
  key: string;

  /** Sends the request. Null when the values can't be sent again: then it can only be looked up. */
  send: ((key: string) => Observable<Saved>) | null;

  /** The request has its own limit, such as `withUploadLimit`, instead of 15 s for the answer. */
  hasOwnLimit?: boolean;

  /**
   * Reads what was saved, after a look-up said that it was. The stored `result` can be empty or
   * only an ID, so it never counts as complete.
   */
  readSaved?: (result: SaveOutcome['result']) => Observable<Saved>;

  /** An earlier try got no answer, so this one starts with the look-up. */
  startsUnanswered?: boolean;

  /** It was refused before the page was loaded again. */
  startsRefused?: ApiProblem;
}

/**
 * How a save ended.
 * - `done`: stored. `saved` is null when only a look-up says so and there was no `readSaved`.
 * - `removed`: stored, and deleted again before it could be read.
 * - `refused`: the server said no; nothing was stored.
 * - `closed`: the server never saw it and never will.
 */
export type SaveEnd<Saved> =
  | { kind: 'done'; saved: Saved | null }
  | { kind: 'removed' }
  | { kind: 'refused' | 'closed'; problem: ApiProblem };

/** What the save needs from `PendingSaves`, which decides when it is looked up. */
export interface SaveWatcher {
  /** A try got no answer. */
  unanswered(save: TrackedSave<unknown>): void;
  ended(save: TrackedSave<unknown>): void;

  /** Looks it up now, unless the server asked to wait. */
  lookUp(save: TrackedSave<unknown>): Promise<void>;
  readOutcome(key: string): Observable<SaveOutcome>;
}

/**
 * One request with one key, from the first try until its result is known. This is the only place
 * that decides whether an error means "not saved" (docs/design/D0.md, "The server says no, or
 * doesn't answer"). Make one with `PendingSaves.start`.
 */
export class TrackedSave<Saved> {
  readonly key: string;

  /** Settles once, when the result is known. Never when the save was forgotten. */
  readonly ended: Promise<SaveEnd<Saved>>;

  /** A try got no answer, so nobody knows whether it worked. */
  readonly isWaiting: Signal<boolean>;

  /** Look-ups wait until then, because the server asked for it. */
  notBeforeMs = 0;

  private request: SaveOptions<Saved>['send'];

  /** Another tab, copied from this one, sent other values with this key. */
  private hasOtherValues = false;

  private readonly gotNoAnswer = signal(false);

  private readonly end = signal<SaveEnd<Saved> | null>(null);

  private readonly forgotten = signal(false);

  private settle!: (end: SaveEnd<Saved>) => void;

  private sending: Promise<SaveEnd<Saved> | null> | null = null;

  private lookingUp: Promise<void> | null = null;

  constructor(
    private options: SaveOptions<Saved>,
    private readonly watcher: SaveWatcher,
  ) {
    this.key = options.key;
    this.request = options.send;
    this.ended = new Promise((resolve) => (this.settle = resolve));
    this.isWaiting = computed(() => this.gotNoAnswer() && this.end() === null && !this.forgotten());

    if (options.startsUnanswered) {
      this.noAnswer();
    } else if (options.startsRefused) {
      this.finish({ kind: 'refused', problem: options.startsRefused });
    }
  }

  /** Also true after the look-up found the result. */
  get wasUnanswered(): boolean {
    return this.gotNoAnswer();
  }

  get isSending(): boolean {
    return this.sending !== null;
  }

  get isForgotten(): boolean {
    return this.forgotten();
  }

  /** False once its values are gone, such as a password: then it can only be looked up. */
  get canRepeat(): boolean {
    return this.request !== null;
  }

  get hasEnded(): boolean {
    return this.end() !== null;
  }

  /** The first try, or the same request again. Null: no answer, and the look-up goes on. */
  send(): Promise<SaveEnd<Saved> | null> {
    if (!this.sending && !this.request) {
      return this.lookUpOnly();
    }

    this.sending ??= this.tryOnce().finally(() => (this.sending = null));

    return this.sending;
  }

  /** Asks the server about the key. An error changes nothing. */
  lookUp(): Promise<void> {
    this.lookingUp ??= this.askOutcome().finally(() => (this.lookingUp = null));

    return this.lookingUp;
  }

  /** Its values can't be kept, because there is a password in them. From now on it only looks up. */
  dropRequest(): void {
    this.request = null;
  }

  /** After a reload only the key was left. The form that opens again knows the rest. */
  equip(options: Pick<SaveOptions<Saved>, 'send' | 'hasOwnLimit' | 'readSaved'>): void {
    this.options = { ...this.options, ...options };
    this.request = options.send;
  }

  /** The person chose to lose it: no look-ups and no result any more. */
  forget(): void {
    this.forgotten.set(true);
  }

  /** Its values are gone, so pressing Save can only ask what became of the earlier try. */
  private async lookUpOnly(): Promise<SaveEnd<Saved> | null> {
    if (!this.end()) {
      await this.watcher.lookUp(this as TrackedSave<unknown>);
    }

    return this.end();
  }

  private async tryOnce(): Promise<SaveEnd<Saved> | null> {
    const send = this.request;

    if (this.end() || !send) {
      return this.end();
    }

    // A look-up can find the result while a second try is still on its way.
    const end = await Promise.race([this.answerOf(send), this.ended]);

    if (end) {
      this.finish(end);
    }

    if (!this.end()) {
      // Before the watcher hears it: no look-up starts while a try is under way.
      this.sending = null;
      this.noAnswer();
    }

    return this.end();
  }

  private async answerOf(send: (key: string) => Observable<Saved>): Promise<SaveEnd<Saved> | null> {
    const isFirstTry = !this.gotNoAnswer();
    const request = defer(() => send(this.key));

    try {
      const saved = await firstValueFrom(
        this.options.hasOwnLimit ? request : withAnswerLimit(request),
      );

      return { kind: 'done', saved };
    } catch (error) {
      const problem = ApiProblem.from(error);

      if (problem.code === REQUEST_CLOSED) {
        return { kind: 'closed', problem: neverArrived() };
      }

      if (isFirstTry && problem.code === KEY_REUSED) {
        this.hasOtherValues = true;
      }

      const refusal = provenRefusal(problem, isFirstTry);

      return refusal && { kind: 'refused', problem: refusal };
    }
  }

  private async askOutcome(): Promise<void> {
    try {
      const outcome = await firstValueFrom(withAnswerLimit(this.watcher.readOutcome(this.key)));
      const end = await this.endOf(outcome);

      if (end) {
        this.finish(end);
      }
    } catch (error) {
      const { status, context } = ApiProblem.from(error);
      const waitS = context['retry_after_s'];

      if (status === 429 && typeof waitS === 'number') {
        this.notBeforeMs = Date.now() + waitS * 1000;
      }
    }
  }

  private async endOf({ state, result, problem }: SaveOutcome): Promise<SaveEnd<Saved> | null> {
    if (this.hasOtherValues && state !== 'working') {
      // What the server knows is about the values of the other tab.
      return { kind: 'closed', problem: state === 'done' ? alreadySaved() : neverArrived() };
    }

    switch (state) {
      case 'done':
        return this.readDone(result);
      case 'refused':
        return { kind: 'refused', problem: lookedUpRefusal(problem) };
      case 'closed':
        return { kind: 'closed', problem: neverArrived() };
      default:
        return null;
    }
  }

  /** Until it can be read, the next look-up tries again: it gets the same answer. */
  private async readDone(result: SaveOutcome['result']): Promise<SaveEnd<Saved>> {
    const { readSaved } = this.options;

    if (!readSaved) {
      return { kind: 'done', saved: null };
    }

    try {
      const saved = await firstValueFrom(withAnswerLimit(defer(() => readSaved(result))));

      return { kind: 'done', saved };
    } catch (error) {
      const problem = ApiProblem.from(error);

      if (problem.kind === 'problem' && problem.status === 404) {
        return { kind: 'removed' };
      }

      throw problem;
    }
  }

  private noAnswer(): void {
    this.gotNoAnswer.set(true);

    if (!this.isForgotten) {
      this.watcher.unanswered(this as TrackedSave<unknown>);
    }
  }

  private finish(end: SaveEnd<Saved>): void {
    if (this.end() || this.isForgotten) {
      return;
    }

    this.end.set(end);
    this.watcher.ended(this as TrackedSave<unknown>);
    this.settle(end);
  }
}
