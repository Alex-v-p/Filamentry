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
  choice: 'mine' | 'other';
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

/**
 * The save that carries out the answer. "Use mine" saves the owner's values over the newer version;
 * "Use the other" takes the other values for the fields in question only.
 */
export function attemptFor<Model>(
  shape: FormShape<Model>,
  answered: AnsweredQuestion<Model>,
): SaveAttempt<Model> {
  const { question, choice } = answered;
  const { base, mine, current, unreadable } = question;
  const { merged } = mergeChanges(shape, { base, mine, theirs: current.values });
  const keys = disputedKeys(question);
  const theirs = pickValues(current.values, keys);

  if (choice === 'mine') {
    return { ...startingFrom(current, merged), notUsed: theirs, answered };
  }

  // Never as Unknown, which nobody typed.
  const readable = keys.filter((key) => !unreadable.includes(key));

  return {
    ...startingFrom(current, { ...merged, ...theirs }),
    notUsed: pickValues(mine, readable),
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
    const { merged } = mergeChanges(shape, { base, mine, theirs: newest.values });

    return {
      kind: 'save',
      attempt: { ...startingFrom(newest, merged), notUsed: null, answered: null },
    };
  }

  if (!answered || hasNews(shape, answered.question, question)) {
    return { kind: 'ask', question };
  }

  return { kind: 'save', attempt: attemptFor(shape, { question, choice: answered.choice }) };
}

/**
 * Goes on with an answer after its save showed a mistake in the form, which holds the combined
 * values since then. Whoever changes a field in question after "Use the other" uses their own value
 * after all.
 */
export function attemptAfterMistakes<Model>(
  shape: FormShape<Model>,
  { question, choice }: AnsweredQuestion<Model>,
  typed: Model,
): SaveAttempt<Model> {
  const { current, conflicts } = question;
  const differing = conflicts.filter(({ keys }) => !isSameIn(shape, keys, typed, current.values));

  if (choice === 'other' && differing.length === 0) {
    const mine = { ...typed, ...pickValues(question.mine, disputedKeys(question)) };
    const base = { ...current.values, ...pickValues(question.base, disputedKeys(question)) };

    return attemptFor(shape, { question: { ...question, base, mine }, choice });
  }

  // The old value typed again is a change too, compared with the version it will replace.
  const changed = differing.filter(({ keys }) => !isSameIn(shape, keys, typed, question.base));
  const base = { ...current.values, ...pickValues(question.base, keysIn(changed)) };

  return attemptFor(shape, {
    question: { ...question, conflicts: differing, base, mine: typed },
    choice: 'mine',
  });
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
