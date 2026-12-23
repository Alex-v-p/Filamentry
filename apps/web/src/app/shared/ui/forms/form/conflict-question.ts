import type { ConflictQuestion, CurrentRecord } from './edit-form-types';
import { FieldConflict, FormShape, isSame, mergeChanges, pickValues } from './merge';
import type { SaveAttempt } from './save-run';

/** A question about a newer version, with everything needed to act on the answer. */
export interface NewerVersionQuestion<Model> extends ConflictQuestion<Model> {
  /** What the owner started from. */
  base: Model;
  mine: Model;
  current: CurrentRecord<Model>;

  /** Fields whose text can't be read. They have no value of the owner's to pass on. */
  unreadable: readonly string[];
}

/** The question as the form shows it. */
export interface OpenQuestion<Model> extends NewerVersionQuestion<Model> {
  /** What was in the fields: typing again takes the question back. */
  typed: Model;
}

export interface AnsweredQuestion<Model> {
  question: NewerVersionQuestion<Model>;

  /** The fields in question that take the value of the other device. The others are the owner's. */
  otherKeys: readonly (keyof Model & string)[];
}

export type NextStep<Model> =
  | { kind: 'ask'; question: NewerVersionQuestion<Model> }
  | { kind: 'save'; attempt: SaveAttempt<Model> };

/** Compares with the newest version. Without `conflicts` there is nothing to ask. */
export function questionAbout<Model>(
  shape: FormShape<Model>,
  sides: Omit<NewerVersionQuestion<Model>, 'conflicts' | 'changedAt'>,
): NewerVersionQuestion<Model> {
  const { base, mine, current } = sides;
  const { conflicts } = mergeChanges(shape, { base, mine, theirs: current.values });

  return { ...sides, conflicts, changedAt: current.changedAt };
}

/** "Use mine" or "Use the other": one choice counts for everything in question. */
export function answerWith<Model>(
  question: NewerVersionQuestion<Model>,
  choice: 'mine' | 'other',
): AnsweredQuestion<Model> {
  return { question, otherKeys: choice === 'other' ? disputedKeys(question) : [] };
}

/** The save that carries out the answer: the owner's changes over the newer version. */
export function attemptFor<Model>(
  shape: FormShape<Model>,
  answered: AnsweredQuestion<Model>,
): SaveAttempt<Model> {
  const { question, otherKeys } = answered;
  const { base, mine, current, unreadable } = question;
  const { merged } = mergeChanges(shape, { base, mine, theirs: current.values });
  const ownKeys = disputedKeys(question).filter((key) => !otherKeys.includes(key));

  // Never as Unknown, which nobody typed.
  const readable = otherKeys.filter((key) => !unreadable.includes(key));

  return {
    ...startingFrom(current, { ...merged, ...pickValues(current.values, otherKeys) }),
    notUsed: { ...pickValues(mine, readable), ...pickValues(current.values, ownKeys) },
    answered,
  };
}

/**
 * What to do with a save that was refused because of this newer version. An answer that was given
 * stays valid as long as the fields in question are still the same there.
 */
export function afterNewerVersion<Model>(
  shape: FormShape<Model>,
  attempt: SaveAttempt<Model>,
  newest: CurrentRecord<Model>,
): NextStep<Model> {
  const { answered } = attempt;
  const question = answered
    ? rebase(shape, answered, newest)
    : questionAbout(shape, {
        base: attempt.base,
        mine: attempt.values,
        current: newest,
        unreadable: [],
      });

  if (question.conflicts.length === 0) {
    const { base, mine } = question;
    const { merged, ownKeys } = mergeChanges(shape, { base, mine, theirs: newest.values });

    return {
      kind: 'save',
      attempt: {
        ...startingFrom(newest, merged),
        // What the owner changed is still compared with the version they started from, also when the
        // other device has the same value by now: it can change there once more.
        base: { ...newest.values, ...pickValues(base, ownKeys) },
        notUsed: null,
        answered: null,
      },
    };
  }

  if (!answered || hasNews(shape, answered.question, question)) {
    return { kind: 'ask', question };
  }

  // What both sides have by now is not in question any more.
  const stillDisputed = disputedKeys(question);
  const otherKeys = answered.otherKeys.filter((key) => stillDisputed.includes(key));

  return { kind: 'save', attempt: attemptFor(shape, { question, otherKeys }) };
}

/**
 * Goes on with an answer after its save showed a mistake in the form, which holds the combined
 * values since then. What is in the form now decides per field in question: still the value of the
 * other device, or one of the owner's.
 */
export function attemptAfterMistakes<Model>(
  shape: FormShape<Model>,
  { question }: AnsweredQuestion<Model>,
  typed: Model,
): SaveAttempt<Model> {
  const { current, conflicts, unreadable } = question;
  const isOther = ({ keys }: FieldConflict<Model>) => isSameIn(shape, keys, typed, current.values);
  const otherKeys = keysIn(conflicts.filter(isOther));

  // The old value typed again is a change too, compared with the version it will replace.
  const comparedWithOld = conflicts.filter(
    (conflict) => isOther(conflict) || !isSameIn(shape, conflict.keys, typed, question.base),
  );

  return attemptFor(shape, {
    question: {
      ...question,
      base: { ...current.values, ...pickValues(question.base, keysIn(comparedWithOld)) },
      mine: { ...typed, ...pickValues(question.mine, otherKeys) },
      unreadable: unreadable.filter((key) => (otherKeys as string[]).includes(key)),
    },
    otherKeys,
  });
}

/** "Use the other", for everything in question. */
export function keepsOther<Model>({ question, otherKeys }: AnsweredQuestion<Model>): boolean {
  return disputedKeys(question).every((key) => otherKeys.includes(key));
}

export function disputedKeys<Model>(question: ConflictQuestion<Model>): (keyof Model & string)[] {
  return keysIn(question.conflicts);
}

/** The same question about a version that is newer still. */
function rebase<Model>(
  shape: FormShape<Model>,
  { question }: AnsweredQuestion<Model>,
  newest: CurrentRecord<Model>,
): NewerVersionQuestion<Model> {
  const { base, mine, current, conflicts, unreadable } = question;
  const { merged } = mergeChanges(shape, { base, mine, theirs: current.values });

  // Compared with the version in question, except where that is still the newest value: there it
  // would look as if only the owner had changed something, and the question would be gone.
  const stillTheSame = conflicts.filter(({ keys }) =>
    isSameIn(shape, keys, newest.values, current.values),
  );

  return questionAbout(shape, {
    base: { ...current.values, ...pickValues(base, keysIn(stillTheSame)) },
    mine: merged,
    current: newest,
    unreadable,
  });
}

/** Whether something is in question that the owner hasn't seen yet. */
function hasNews<Model>(
  { fields }: FormShape<Model>,
  before: NewerVersionQuestion<Model>,
  now: NewerVersionQuestion<Model>,
): boolean {
  const known = new Set(disputedKeys(before));

  return disputedKeys(now).some(
    (key) => !known.has(key) || !isSame(fields, key, before.current.values, now.current.values),
  );
}

function keysIn<Model>(conflicts: readonly FieldConflict<Model>[]): (keyof Model & string)[] {
  return conflicts.flatMap(({ keys }) => keys);
}

function isSameIn<Model>(
  { fields }: FormShape<Model>,
  keys: readonly (keyof Model & string)[],
  first: Model,
  second: Model,
): boolean {
  return keys.every((key) => isSame(fields, key, first, second));
}

function startingFrom<Model>({ values: base, version }: CurrentRecord<Model>, values: Model) {
  return { values, base, version };
}
