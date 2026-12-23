import { Observable, defer, firstValueFrom } from 'rxjs';

import { UserIntent } from '../../../../core/api/idempotency';
import { ApiProblem } from '../../../../core/api/problem';
import { createSaveState } from '../../../../core/data/save-state';
import { withAnswerLimit } from './answer-limit';
import {
  ConflictQuestion,
  CurrentRecord,
  EditFormOptions,
  LoadedRecord,
  SaveRequest,
} from './edit-form-types';
import { isSame, isSameRecord, keysOf, mergeChanges } from './merge';

export interface SaveAttempt<Model> extends LoadedRecord<Model> {
  /** The values this save starts from. */
  base: Model;
  notUsed: Partial<Model> | null;
}

export type SaveResult<Model, Saved> =
  | { kind: 'saved'; saved: Saved; attempt: SaveAttempt<Model> }
  | { kind: 'failed'; problem: ApiProblem }
  | {
      kind: 'asking';
      question: ConflictQuestion<Model>;
      current: CurrentRecord<Model>;
      attempt: SaveAttempt<Model>;
    };

type SaveRunOptions<Model extends object, Saved> = Pick<
  EditFormOptions<Model, Saved>,
  'fields' | 'send' | 'sendToAdded' | 'readCurrent' | 'readSaved'
>;

/** A save that was done although its answer never came. */
interface EarlierSave<Model, Saved> {
  request: SaveRequest<Model>;
  saved: Saved;
}

/** The new record exists already, with other values, and the page can't change it from here. */
export const ALREADY_ADDED = 'already_added';

/** The server knows the key from a request with other values. */
const KEY_REUSED = 'idempotency_key_reused';

/** The key belongs to the form, not to its values: they may change before the next try. */
const THIS_FORM = 'form';

/** Another device can win again between reading and saving, but not forever. */
const MOST_ROUNDS = 6;

/**
 * Sends the values of one form. Every try uses the same idempotency key until one succeeds, also
 * when the values changed in between, so a save without an answer is never done a second time.
 *
 * When the server refuses because of a newer version, it reads that version and combines what only
 * one side changed; for the rest the owner is asked. It changes nothing in the form itself.
 */
export class SaveRun<Model extends object, Saved> {
  private readonly intent = new UserIntent();

  private readonly sender = createSaveState();

  /** Sent without a clear answer, the last one at the end. One of them may have been saved. */
  private unanswered: SaveRequest<Model>[] = [];

  /** The new record of this form, when an earlier try turned out to have added it. */
  private added: EarlierSave<Model, Saved> | null = null;

  constructor(private readonly options: SaveRunOptions<Model, Saved>) {}

  /** The next save is about something else, or starts from a record that was just read. */
  startOver(): void {
    this.intent.reset();
    this.unanswered = [];
    this.added = null;
  }

  async run(first: SaveAttempt<Model>): Promise<SaveResult<Model, Saved>> {
    const isNew = first.version === null;
    let attempt = this.added ? this.asChangeOf(this.added, first) : first;

    for (let round = 0; round < MOST_ROUNDS; round++) {
      if (this.added && isSameRecord(this.options.fields, attempt.values, attempt.base)) {
        return { kind: 'saved', saved: this.added.saved, attempt };
      }

      if (this.added && !this.options.sendToAdded) {
        return { kind: 'failed', problem: alreadyAdded() };
      }

      const saved = await this.send(attempt);

      if (this.sender.status() === 'saved') {
        return { kind: 'saved', saved: saved as Saved, attempt };
      }

      const problem = this.sender.problem()!;
      const isKeyReused = problem.code === KEY_REUSED;

      if (isKeyReused) {
        const earlier = await this.findEarlierSave();

        if (earlier instanceof ApiProblem) {
          return { kind: 'failed', problem: earlier };
        }

        if (isNew) {
          if (!earlier) {
            return { kind: 'failed', problem: alreadyAdded() };
          }

          this.added = earlier;
          this.unanswered = [];
          attempt = this.asChangeOf(earlier, attempt);
          continue;
        }

        // The version number already keeps a change of a record from being done twice.
        this.intent.reset();
      }

      const { readCurrent } = this.options;
      const isStale = isKeyReused || this.sender.status() === 'changed_elsewhere';

      if (!isStale || !readCurrent || isNew) {
        return { kind: 'failed', problem };
      }

      const current = await answerOf(readCurrent);

      if (current instanceof ApiProblem) {
        return { kind: 'failed', problem: current };
      }

      const { changedAt, values, version } = current;
      const { merged, conflicts } = this.merge(attempt.base, attempt.values, values);

      if (conflicts.length > 0) {
        return { kind: 'asking', question: { conflicts, changedAt }, current, attempt };
      }

      attempt = { values: merged, base: values, version, notUsed: attempt.notUsed };
    }

    return { kind: 'failed', problem: this.sender.problem()! };
  }

  merge(base: Model, mine: Model, theirs: Model) {
    const unconfirmed = this.unanswered.at(-1)?.values;

    return mergeChanges(this.options.fields, { base, mine, theirs, unconfirmed });
  }

  private async send({
    values,
    version,
    base,
    notUsed,
  }: SaveAttempt<Model>): Promise<Saved | undefined> {
    const { fields } = this.options;
    const changedKeys = keysOf(fields).filter((key) => !isSame(fields, key, values, base));
    const changes = Object.fromEntries(
      changedKeys.map((key) => [key, values[key]]),
    ) as Partial<Model>;
    const idempotencyKey = this.intent.keyFor(THIS_FORM);
    const request = { values, version, notUsed, changes, idempotencyKey };

    const saved = await this.sender.save(
      this.intent.run(THIS_FORM, () => withAnswerLimit(this.deliver(request))),
    );

    // With an answer in the API's own format it is certain that nothing was saved.
    if (this.sender.status() === 'failed' && this.sender.problem()?.kind !== 'problem') {
      this.unanswered.push(request);
    }

    return saved;
  }

  private deliver(request: SaveRequest<Model>): Observable<Saved> {
    const { added } = this;
    const { send, sendToAdded } = this.options;

    return defer(() => (added && sendToAdded ? sendToAdded(added.saved, request) : send(request)));
  }

  /**
   * Finds out which try was saved, by sending each of them again unchanged: the server gives its
   * first answer to that one and refuses the others, so nothing is done twice.
   */
  private async findEarlierSave(): Promise<EarlierSave<Model, Saved> | ApiProblem | null> {
    const key = this.intent.keyFor(THIS_FORM);
    const candidates = this.unanswered.filter(({ idempotencyKey }) => idempotencyKey === key);

    for (const request of candidates.reverse()) {
      const saved = await answerOf(() => this.deliver(request));

      if (!(saved instanceof ApiProblem)) {
        this.intent.reset();
        this.unanswered = [request];
        return { request, saved };
      }

      if (saved.code !== KEY_REUSED) {
        return saved;
      }
    }

    return null;
  }

  /** What is left to save once the record turned out to exist. */
  private asChangeOf(
    { request, saved }: EarlierSave<Model, Saved>,
    attempt: SaveAttempt<Model>,
  ): SaveAttempt<Model> {
    const record = this.options.readSaved?.(saved) ?? request;

    return { ...attempt, base: record.values, version: record.version };
  }
}

function alreadyAdded(): ApiProblem {
  return new ApiProblem({
    kind: 'problem',
    status: 409,
    code: ALREADY_ADDED,
    detail: 'An earlier try worked after all, with what you typed then.',
  });
}

async function answerOf<Result>(request: () => Observable<Result>): Promise<Result | ApiProblem> {
  try {
    return await firstValueFrom(withAnswerLimit(defer(request)));
  } catch (error) {
    return ApiProblem.from(error);
  }
}
