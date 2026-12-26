import { survivesJson } from '../../../../core/api/idempotency';
import type { AnsweredQuestion } from './conflict-question';
import { LoadedRecord } from './edit-form-types';
import type { KeptKeys } from './form-keys';
import { FieldDescriptions, isNewerVersion, keysOf } from './merge';
import type { SaveAttempt } from './save-run';

/**
 * Where typed values are kept. Passwords and codes are kept nowhere. A chosen file stays in memory
 * after its form closed, but a reload loses it.
 */
export type KeptIn = 'memory' | 'storage';

/** What a form was, outside the form: the typed values and what they were based on. */
export interface FormDraft<Model> {
  values: Partial<Model>;
  base: Partial<Model>;
  version: number | null;

  /** The answer to a question about a newer version, when its save found a mistake. */
  answered: AnsweredQuestion<Model> | null;

  /** Fields that had a value which isn't kept, so it has to be filled in again. */
  missing: readonly string[];

  /** Its next save has the same key as in a copy of this tab, for the same values. */
  keys: KeptKeys;
}

/** An attempt as it is kept over a reload. */
export interface KeptAttempt<Model> {
  attempt: SaveAttempt<Model>;

  /** False when a password or a file is missing here: then it can only be looked up. */
  canRepeat: boolean;
}

/** The record as it was loaded, or what was kept of the form. */
export function withDraft<Model>(
  record: LoadedRecord<Model>,
  draft: FormDraft<Model>,
  hasOpenSave: boolean,
) {
  // The newer version can be the form's own save, as long as nobody knows whether it worked.
  const isNewer = isNewerVersion(record.version, draft.version) && !hasOpenSave;

  return {
    values: { ...record.values, ...draft.values },
    base: { values: { ...record.values, ...draft.base }, version: draft.version },
    newer: isNewer ? { ...record, changedAt: null } : null,
  };
}

export interface FormToKeep<Model> {
  values: Model;
  base: LoadedRecord<Model>;
  answered: AnsweredQuestion<Model> | null;

  /** Of an earlier reload, and still not filled in. */
  missing: readonly string[];
  keys: KeptKeys;
}

export function draftOf<Model>(
  fields: FieldDescriptions<Model>,
  { values, base, answered, missing, keys }: FormToKeep<Model>,
  keptIn: KeptIn,
): FormDraft<Model> {
  return {
    values: keptValues(fields, values, keptIn),
    base: keptValues(fields, base.values, keptIn),
    version: base.version,
    answered: answered && keptAnswer(fields, answered, keptIn),
    missing: keysOf(fields).filter(
      (key) => missing.includes(key) || (!!values[key] && !isKept(fields, key, values, keptIn)),
    ),
    keys,
  };
}

/** Whether a password was typed: then the same values can't be sent once the form is gone. */
export function hasSecrets<Model>(fields: FieldDescriptions<Model>, values: Model): boolean {
  return keysOf(fields).some((key) => !!fields[key].secret && !!values[key]);
}

export function withoutSecrets<Model>(
  fields: FieldDescriptions<Model>,
  values: Partial<Model>,
): Partial<Model> {
  return keptValues(fields, values as Model, 'memory');
}

export function storedAttempt<Model>(
  fields: FieldDescriptions<Model>,
  attempt: SaveAttempt<Model>,
): KeptAttempt<Model> {
  const { values } = attempt;
  const isWhole = keysOf(fields).every(
    (key) => !values[key] || isKept(fields, key, values, 'storage'),
  );

  return {
    attempt: keptAttempt(fields, attempt, 'storage'),
    canRepeat: isWhole && survivesJson(keptAttempt(fields, attempt, 'memory')),
  };
}

export function keptAttempt<Model>(
  fields: FieldDescriptions<Model>,
  attempt: SaveAttempt<Model>,
  keptIn: KeptIn,
): SaveAttempt<Model> {
  const { values, base, notUsed, answered } = attempt;

  return {
    ...attempt,
    // Without its secrets it is only ever compared and shown, never sent.
    values: keptValues(fields, values, keptIn) as Model,
    base: keptValues(fields, base, keptIn) as Model,
    notUsed: notUsed && keptValues(fields, notUsed as Model, keptIn),
    answered: answered && keptAnswer(fields, answered, keptIn),
  };
}

function keptAnswer<Model>(
  fields: FieldDescriptions<Model>,
  { question, otherKeys }: AnsweredQuestion<Model>,
  keptIn: KeptIn,
): AnsweredQuestion<Model> | null {
  const { base, mine, current, changedAt, unreadable } = question;

  // These hold the values as text.
  const conflicts = question.conflicts.filter(({ keys }) =>
    keys.every((key) => !fields[key].secret),
  );
  const keptKeys = conflicts.flatMap(({ keys }) => keys);

  if (!conflicts.length) {
    return null;
  }

  return {
    otherKeys: otherKeys.filter((key) => keptKeys.includes(key)),
    question: {
      base: keptValues(fields, base, keptIn) as Model,
      mine: keptValues(fields, mine, keptIn) as Model,
      current: { ...current, values: keptValues(fields, current.values, keptIn) as Model },
      conflicts,
      changedAt,
      unreadable,
    },
  };
}

function keptValues<Model>(
  fields: FieldDescriptions<Model>,
  values: Model,
  keptIn: KeptIn,
): Partial<Model> {
  const keys = keysOf(fields).filter(
    (key) => key in (values as object) && isKept(fields, key, values, keptIn),
  );

  return Object.fromEntries(keys.map((key) => [key, values[key]])) as Partial<Model>;
}

function isKept<Model>(
  fields: FieldDescriptions<Model>,
  key: keyof Model & string,
  values: Model,
  keptIn: KeptIn,
): boolean {
  return !fields[key].secret && (keptIn === 'memory' || !holdsFile(values[key]));
}

/** Whether something is a chosen file, also inside a list or an object, such as several photos. */
export function holdsFile(value: unknown): boolean {
  if (value instanceof Blob || value instanceof FileList || value instanceof FormData) {
    return true;
  }

  return typeof value === 'object' && value !== null && Object.values(value).some(holdsFile);
}
