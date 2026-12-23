import { defer, firstValueFrom } from 'rxjs';

import { UserIntent } from '../../../../core/api/idempotency';
import { ApiProblem } from '../../../../core/api/problem';
import { createSaveState } from '../../../../core/data/save-state';
import { withAnswerLimit } from './answer-limit';
import { ConflictQuestion, CurrentRecord, EditFormOptions, LoadedRecord } from './edit-form-types';
import { isSame, keysOf, mergeChanges } from './merge';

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
  'fields' | 'send' | 'readCurrent'
>;

/** Another device can win again between reading and saving, but not forever. */
const MOST_AUTOMATIC_MERGES = 5;

/**
 * Sends the values of one form. A retry of the same values uses the same idempotency key. When the
 * server refuses because of a newer version, it reads that version and combines what only one side
 * changed; for the rest the owner is asked. It changes nothing in the form itself.
 */
export class SaveRun<Model extends object, Saved> {
  private readonly intent = new UserIntent();

  private readonly sender = createSaveState();

  /** Values sent without an answer. They may have been saved after all. */
  private unconfirmed: Model | null = null;

  constructor(private readonly options: SaveRunOptions<Model, Saved>) {}

  async run(first: SaveAttempt<Model>): Promise<SaveResult<Model, Saved>> {
    let attempt = first;

    for (let round = 0; round <= MOST_AUTOMATIC_MERGES; round++) {
      const saved = await this.send(attempt);

      if (this.sender.status() === 'saved') {
        this.unconfirmed = null;
        return { kind: 'saved', saved: saved as Saved, attempt };
      }

      if (this.sender.status() !== 'changed_elsewhere' || !this.options.readCurrent) {
        break;
      }

      const current = await this.readCurrent(this.options.readCurrent);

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

    const problem = this.sender.problem()!;

    if (problem.isConnectionProblem) {
      this.unconfirmed = attempt.values;
    }

    return { kind: 'failed', problem };
  }

  merge(base: Model, mine: Model, theirs: Model) {
    const { unconfirmed } = this;

    return mergeChanges(this.options.fields, { base, mine, theirs, unconfirmed });
  }

  private send({ values, version, base, notUsed }: SaveAttempt<Model>): Promise<Saved | undefined> {
    const { fields, send } = this.options;
    const changedKeys = keysOf(fields).filter((key) => !isSame(fields, key, values, base));
    const changes = Object.fromEntries(
      changedKeys.map((key) => [key, values[key]]),
    ) as Partial<Model>;
    const request = { values, version, notUsed, changes };

    return this.sender.save(
      this.intent.run(request, (idempotencyKey) =>
        withAnswerLimit(defer(() => send({ ...request, idempotencyKey }))),
      ),
    );
  }

  private async readCurrent(
    read: NonNullable<SaveRunOptions<Model, Saved>['readCurrent']>,
  ): Promise<CurrentRecord<Model> | ApiProblem> {
    try {
      return await firstValueFrom(withAnswerLimit(defer(read)));
    } catch (error) {
      return ApiProblem.from(error);
    }
  }
}
