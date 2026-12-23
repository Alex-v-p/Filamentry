import { computed, signal } from '@angular/core';
import { Observable, defer, firstValueFrom } from 'rxjs';

import { RequestKey } from '../../../../core/api/idempotency';
import { ApiProblem } from '../../../../core/api/problem';
import { withAnswerLimit } from '../../../../core/saves/answer-limit';
import { PendingSaves } from '../../../../core/saves/pending-saves';
import { combinedWithNewest, isStale, needsSignIn } from '../../../../core/saves/save-rules';
import { SaveEnd, TrackedSave } from '../../../../core/saves/tracked-save';
import {
  ConflictQuestion,
  CurrentRecord,
  EditFormOptions,
  LoadedRecord,
  SaveOutcome,
  SaveRequest,
} from './edit-form-types';
import { DraftSave, draftSaveOf } from './form-drafts';
import { isSame, keysOf, mergeChanges } from './merge';

export interface SaveAttempt<Model> extends LoadedRecord<Model> {
  /** The values this save starts from. */
  base: Model;
  notUsed: Partial<Model> | null;

  /** "Use the other": the form ends in another way than after a normal save. */
  keepsOther: boolean;
}

/** One attempt under way or without an answer, with the key it was sent with. */
export interface OpenSave<Model, Saved> {
  attempt: SaveAttempt<Model>;
  save: TrackedSave<Saved>;
}

/** An attempt that the server refused only because the session had ended. */
export interface UnsentSave<Model> {
  attempt: SaveAttempt<Model>;
  key: string;
}

export type SaveResult<Model, Saved> =
  | { kind: 'saved'; saved: Saved; attempt: SaveAttempt<Model> }
  | { kind: 'removed' }
  | {
      kind: 'failed';
      problem: ApiProblem;

      /** The record as it is now, combined with what was typed: the next save starts from it. */
      newest?: { values: Model; current: CurrentRecord<Model> };
    }
  | {
      kind: 'asking';
      question: ConflictQuestion<Model>;
      current: CurrentRecord<Model>;
      attempt: SaveAttempt<Model>;
    };

/** `isLate`: a look-up found it, while nobody was waiting for an answer. */
type ShowResult<Model, Saved> = (result: SaveResult<Model, Saved>, isLate: boolean) => SaveOutcome;

type SaveRunOptions<Model extends object, Saved> = Pick<
  EditFormOptions<Model, Saved>,
  'fields' | 'send' | 'hasOwnLimit' | 'readStored' | 'readCurrent'
>;

/** Another device can win again between reading and saving, but not forever. */
const MOST_ROUNDS = 6;

/**
 * Sends the values of one form, one request at a time. Without an answer the same request stays
 * open, with its key, until its result is known; only then can other values go out, with a new key.
 *
 * When the server refuses because of a newer version, it reads that version and combines what only
 * one side changed; for the rest the owner is asked. It changes nothing in the form itself.
 */
export class SaveRun<Model extends object, Saved> {
  private readonly key = new RequestKey();

  private readonly current = signal<OpenSave<Model, Saved> | null>(null);

  private readonly isSaving = signal(false);

  private readonly refusedForSignIn = signal<UnsentSave<Model> | null>(null);

  /** The answer to the current save, worked out once, whoever finds it. */
  private settled: Promise<SaveOutcome> = Promise.resolve('busy');

  private rounds = 0;

  /** Somebody waits for the answer. */
  readonly saving = this.isSaving.asReadonly();

  /** The person chose to lose the open save, for example by signing out. Then `release` it. */
  readonly isForgotten = computed(() => this.current()?.save.isForgotten ?? false);

  /** Nobody knows whether the open save worked, also while it is sent a second time. */
  readonly noAnswer = computed(() => {
    const open = this.current();

    return open !== null && !this.isForgotten() && (open.save.wasUnanswered || !this.isSaving());
  });

  constructor(
    private readonly options: SaveRunOptions<Model, Saved>,
    private readonly pending: PendingSaves,
    private readonly showResult: ShowResult<Model, Saved>,
  ) {}

  run(attempt: SaveAttempt<Model>): Promise<SaveOutcome> {
    if (this.isSaving() || this.current()) {
      return Promise.resolve('busy');
    }

    this.rounds = 0;

    return this.start(attempt);
  }

  /** The same values with the same key. */
  async sendAgain(): Promise<SaveOutcome> {
    const open = this.current();

    return open && !this.isSaving() ? this.send(open) : 'busy';
  }

  /** Goes on with a save from before the form was closed. Its result may be known by now. */
  resume(open: OpenSave<Model, Saved>): void {
    this.current.set(open);
    this.settled = open.save.ended.then((end) => this.settle(open, end));
  }

  /** Goes on with a save that was kept as text, during a sign-in. */
  restore({ attempt, key }: UnsentSave<Model>, isUnanswered: boolean, canRepeat: boolean): void {
    if (isUnanswered) {
      this.resume({ attempt, save: this.track(attempt, key, canRepeat, true) });
    } else if (canRepeat) {
      this.waitForSignIn({ attempt, key });
    }
  }

  /** The key goes with the draft, so that a try after signing in is still the same save. */
  draft(): DraftSave<Model> | undefined {
    const { fields } = this.options;
    const open = this.current();
    const unsent = this.refusedForSignIn();

    if (open && !this.isForgotten()) {
      return draftSaveOf(fields, { attempt: open.attempt, key: open.save.key }, true);
    }

    return unsent ? draftSaveOf(fields, unsent, false) : undefined;
  }

  /** The form closes, and its save goes on without it; or the save was forgotten. */
  release(): OpenSave<Model, Saved> | null {
    const open = this.current();

    this.current.set(null);
    this.isSaving.set(false);

    return open;
  }

  /** The next save is about something else, or starts from a record that was just read. */
  startOver(): void {
    this.key.reset();
    this.refusedForSignIn.set(null);
  }

  merge(base: Model, mine: Model, theirs: Model) {
    return mergeChanges(this.options.fields, { base, mine, theirs });
  }

  private start(attempt: SaveAttempt<Model>): Promise<SaveOutcome> {
    const key = this.key.keyFor(this.requestOf(attempt));
    const open = { attempt, save: this.track(attempt, key, true, false) };

    this.refusedForSignIn.set(null);
    this.resume(open);

    return this.send(open);
  }

  private async send(open: OpenSave<Model, Saved>): Promise<SaveOutcome> {
    this.isSaving.set(true);

    if (await open.save.send()) {
      return this.settled;
    }

    // Closed or forgotten meanwhile.
    if (this.current() !== open) {
      return 'busy';
    }

    this.isSaving.set(false);

    return 'no_answer';
  }

  private async settle(open: OpenSave<Model, Saved>, end: SaveEnd<Saved>): Promise<SaveOutcome> {
    const { attempt, save } = open;

    // The form closed, and something else follows this save now.
    if (this.current() !== open) {
      return 'busy';
    }

    this.key.reset();

    if (end.kind === 'done') {
      return this.finish({ kind: 'saved', saved: end.saved as Saved, attempt });
    }

    if (end.kind === 'removed') {
      return this.finish({ kind: 'removed' });
    }

    const { problem } = end;

    if (needsSignIn(problem)) {
      this.waitForSignIn({ attempt, key: save.key });
    }

    const newest = isStale(problem) ? await this.readNewest(attempt) : null;

    if (this.current() !== open) {
      return 'busy';
    }

    if (!newest) {
      return this.finish({ kind: 'failed', problem });
    }

    const { conflicts, merged, current } = newest;
    const { changedAt, values, version } = current;

    if (conflicts.length > 0) {
      return this.finish({ kind: 'asking', question: { conflicts, changedAt }, current, attempt });
    }

    this.rounds++;

    // What was looked up is never sent again by itself: the owner may be doing something else.
    if (save.wasUnanswered || this.rounds >= MOST_ROUNDS) {
      return this.finish({
        kind: 'failed',
        problem: combinedWithNewest(problem),
        newest: { values: merged, current },
      });
    }

    return this.start({ ...attempt, values: merged, base: values, version });
  }

  private finish(result: SaveResult<Model, Saved>): SaveOutcome {
    const isLate = !this.isSaving();

    this.current.set(null);
    this.isSaving.set(false);

    return this.showResult(result, isLate);
  }

  /** Nothing was stored. The same values keep their key; other values get a new one. */
  private waitForSignIn(unsent: UnsentSave<Model>): void {
    this.key.restore(unsent.key, this.requestOf(unsent.attempt));
    this.refusedForSignIn.set(unsent);
  }

  private async readNewest({ base, values, version }: SaveAttempt<Model>) {
    const { readCurrent } = this.options;

    if (!readCurrent || version === null) {
      return null;
    }

    const current = await answerOf(readCurrent);

    return current && { current, ...this.merge(base, values, current.values) };
  }

  private track(
    attempt: SaveAttempt<Model>,
    key: string,
    canRepeat: boolean,
    startsUnanswered: boolean,
  ): TrackedSave<Saved> {
    const { send, hasOwnLimit, readStored } = this.options;
    const request = this.requestOf(attempt);

    return this.pending.start<Saved>({
      key,
      send: canRepeat ? (idempotencyKey) => send({ ...request, idempotencyKey }) : null,
      hasOwnLimit,
      readSaved: readStored,
      startsUnanswered,
    });
  }

  private requestOf({
    values,
    version,
    base,
    notUsed,
  }: SaveAttempt<Model>): Omit<SaveRequest<Model>, 'idempotencyKey'> {
    const { fields } = this.options;
    const changedKeys = keysOf(fields).filter((key) => !isSame(fields, key, values, base));
    const changes = Object.fromEntries(
      changedKeys.map((key) => [key, values[key]]),
    ) as Partial<Model>;

    return { values, version, notUsed, changes };
  }
}

async function answerOf<Result>(request: () => Observable<Result>): Promise<Result | null> {
  try {
    return await firstValueFrom(withAnswerLimit(defer(request)));
  } catch {
    return null;
  }
}
