import { computed, signal, untracked } from '@angular/core';
import { Observable, defer, firstValueFrom } from 'rxjs';

import { RequestKey } from '../../../../core/api/idempotency';
import { ApiProblem } from '../../../../core/api/problem';
import { withAnswerLimit } from '../../../../core/saves/answer-limit';
import { PendingSaves } from '../../../../core/saves/pending-saves';
import {
  changedOnce,
  isStale,
  keepsChanging,
  needsSignIn,
} from '../../../../core/saves/save-rules';
import { SaveEnd, TrackedSave } from '../../../../core/saves/tracked-save';
import { AnsweredQuestion, NewerVersionQuestion, afterNewerVersion } from './conflict-question';
import {
  CurrentRecord,
  EditFormOptions,
  LoadedRecord,
  SaveOutcome,
  SaveRequest,
} from './edit-form-types';
import { DraftSave, draftSaveOf } from './form-drafts';
import { isSame, keysOf } from './merge';

export interface SaveAttempt<Model> extends LoadedRecord<Model> {
  /** The values this save starts from. */
  base: Model;
  notUsed: Partial<Model> | null;

  /** The answer it carries out. It goes along until it is saved, so that nothing can lose it. */
  answered: AnsweredQuestion<Model> | null;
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
  | { kind: 'mistakes'; attempt: SaveAttempt<Model> }
  | { kind: 'asking'; question: NewerVersionQuestion<Model> }
  | {
      kind: 'failed';
      problem: ApiProblem;

      /** Not sent any more, but it starts from the newest version. */
      next?: SaveAttempt<Model>;
    };

interface SaveRunEvents<Model, Saved> {
  /** `isLate`: it came after a look-up, while nobody was waiting for an answer. */
  ended: (result: SaveResult<Model, Saved>, isLate: boolean) => SaveOutcome;

  /** A newer version had changes in other fields, and is saved now with the owner's on top. */
  combined: (attempt: SaveAttempt<Model>) => void;

  /** Whether combined values pass the checks of the form. */
  accepts: (values: Model) => boolean;
}

type SaveRunOptions<Model extends object, Saved> = Pick<
  EditFormOptions<Model, Saved>,
  'fields' | 'groups' | 'send' | 'hasOwnLimit' | 'readStored' | 'readCurrent' | 'neverCombines'
>;

/** Another device can win again between reading and saving, but not forever: then the app stops. */
const MOST_REFUSALS = 4;

/**
 * Sends the values of one form, one request at a time. Without an answer the same request stays
 * open, with its key, until its result is known; only then can other values go out, with a new key.
 *
 * When the server refuses because of a newer version, it reads that version and combines what only
 * one side changed and saves again; about the rest the owner is asked. An answer stays with its save
 * through all of that. It changes nothing in the form itself.
 */
export class SaveRun<Model extends object, Saved> {
  private readonly key = new RequestKey();

  private readonly current = signal<OpenSave<Model, Saved> | null>(null);

  private readonly isSaving = signal(false);

  private readonly refusedForSignIn = signal<UnsentSave<Model> | null>(null);

  /** The answer to the current save, worked out once, whoever finds it. */
  private settled: Promise<SaveOutcome> = Promise.resolve('busy');

  /** How often in a row a newer version came first. */
  private refusals = 0;

  /** The owner pressed Save and still waits for the result. */
  private isAwaited = false;

  /** To notice that everything was discarded since the form opened. */
  private readonly discardsBefore = signal(0);

  /** Somebody waits for the answer. */
  readonly saving = this.isSaving.asReadonly();

  /** The person chose to lose everything by signing out, also without an open save. */
  readonly isForgotten = computed(() => this.pending.discards() !== this.discardsBefore());

  /** Nobody knows whether the open save worked, also while it is sent a second time. */
  readonly noAnswer = computed(() => {
    const open = this.current();

    return open !== null && !this.isForgotten() && (open.save.wasUnanswered || !this.isSaving());
  });

  constructor(
    private readonly options: SaveRunOptions<Model, Saved>,
    private readonly pending: PendingSaves,
    private readonly events: SaveRunEvents<Model, Saved>,
  ) {
    this.discardsBefore.set(untracked(pending.discards));
  }

  run(attempt: SaveAttempt<Model>): Promise<SaveOutcome> {
    if (this.isSaving() || this.current() || this.isForgotten()) {
      return Promise.resolve('busy');
    }

    this.refusals = 0;
    this.isAwaited = true;

    return this.start(attempt);
  }

  /** The same values with the same key. */
  async sendAgain(): Promise<SaveOutcome> {
    const open = this.current();

    if (!open || this.isSaving()) {
      return 'busy';
    }

    this.isAwaited = true;

    return this.send(open);
  }

  /** Goes on with a save from before the form was closed. Its result may be known by now. */
  resume(open: OpenSave<Model, Saved>): void {
    // The refusal came while the form was closed: it opens with the reason and sends nothing.
    const mayRepeat = !open.save.hasEnded && open.save.canRepeat;

    this.current.set(open);
    this.settled = open.save.ended.then((end) => this.settle(open, end, mayRepeat));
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
    this.discardsBefore.set(this.pending.discards());

    return open;
  }

  /** The next save is about something else, or starts from a record that was just read. */
  startOver(): void {
    this.key.reset();
    this.refusedForSignIn.set(null);
  }

  private start(attempt: SaveAttempt<Model>): Promise<SaveOutcome> {
    const key = this.key.keyFor(this.requestOf(attempt));
    const open = { attempt, save: this.track(attempt, key, true, false) };

    this.refusedForSignIn.set(null);
    this.resume(open);

    return this.send(open);
  }

  private async send(open: OpenSave<Model, Saved>): Promise<SaveOutcome> {
    // Read now: a newer version can start the next save before this one's answer gets here.
    const { settled } = this;

    this.isSaving.set(true);

    if (await open.save.send()) {
      return settled;
    }

    if (this.hasLetGoOf(open)) {
      return 'busy';
    }

    this.isSaving.set(false);
    this.isAwaited = false;

    return 'no_answer';
  }

  private async settle(
    open: OpenSave<Model, Saved>,
    end: SaveEnd<Saved>,
    mayRepeat: boolean,
  ): Promise<SaveOutcome> {
    const { attempt, save } = open;

    if (this.hasLetGoOf(open)) {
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

    const { readCurrent, neverCombines } = this.options;
    const mayCombine = isStale(problem) && !neverCombines && attempt.version !== null;

    if (!mayCombine || !readCurrent) {
      return this.finish({ kind: 'failed', problem });
    }

    const current = await answerOf(readCurrent);

    if (this.hasLetGoOf(open)) {
      return 'busy';
    }

    // Without the newest version nothing can be combined, so nothing is saved.
    if (current instanceof ApiProblem) {
      return this.finish({ kind: 'failed', problem: current });
    }

    return this.saveOver(current, attempt, problem, mayRepeat);
  }

  /** Nothing was stored, because this newer version came first. */
  private saveOver(
    current: CurrentRecord<Model>,
    attempt: SaveAttempt<Model>,
    refusal: ApiProblem,
    mayRepeat: boolean,
  ): Promise<SaveOutcome> | SaveOutcome {
    const step = afterNewerVersion(this.options, attempt, current);

    if (step.kind === 'ask') {
      return this.finish({ kind: 'asking', question: step.question });
    }

    const next = step.attempt;

    this.refusals++;

    if (this.refusals >= MOST_REFUSALS) {
      return this.finish({ kind: 'failed', problem: keepsChanging(refusal), next });
    }

    if (!mayRepeat) {
      return this.finish({ kind: 'failed', problem: changedOnce(refusal), next });
    }

    if (!this.events.accepts(next.values)) {
      return this.finish({ kind: 'mistakes', attempt: next });
    }

    this.events.combined(next);

    return this.start(next);
  }

  /** The form closed, so something else follows this save now; or the owner discarded it. */
  private hasLetGoOf(open: OpenSave<Model, Saved>): boolean {
    return this.current() !== open || this.isForgotten();
  }

  private finish(result: SaveResult<Model, Saved>): SaveOutcome {
    const isLate = !this.isAwaited;

    this.isAwaited = false;
    this.current.set(null);
    this.isSaving.set(false);

    return this.events.ended(result, isLate);
  }

  /** Nothing was stored. The same values keep their key; other values get a new one. */
  private waitForSignIn(unsent: UnsentSave<Model>): void {
    this.key.restore(unsent.key, this.requestOf(unsent.attempt));
    this.refusedForSignIn.set(unsent);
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

async function answerOf<Result>(request: () => Observable<Result>): Promise<Result | ApiProblem> {
  try {
    return await firstValueFrom(withAnswerLimit(defer(request)));
  } catch (error) {
    return ApiProblem.from(error);
  }
}
