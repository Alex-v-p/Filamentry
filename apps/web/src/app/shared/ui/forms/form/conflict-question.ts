import { ConflictQuestion, CurrentRecord } from './edit-form-types';
import { pickConflicting } from './merge';
import { SaveAttempt } from './save-run';

/** A question about a newer version, with everything needed to act on the answer. */
export interface OpenQuestion<Model> extends ConflictQuestion<Model> {
  /** What was in the fields: typing again takes the question back. */
  typed: Model;
  mine: Model;
  base: Model;
  current: CurrentRecord<Model>;

  /** Fields whose text can't be read. They have no value of the owner's to pass on. */
  unreadable: readonly string[];
}

/** "Use mine": saves `merged`, the owner's values, over the newer version. */
export function mineAttempt<Model>(
  { conflicts, current }: OpenQuestion<Model>,
  merged: Model,
): SaveAttempt<Model> {
  const { values, version } = current;

  return {
    values: merged,
    base: values,
    version,
    notUsed: pickConflicting(values, conflicts),
    keepsOther: false,
  };
}

/** "Use the other": takes the other value for the fields in question only. */
export function otherAttempt<Model>(
  { conflicts, current, mine, unreadable }: OpenQuestion<Model>,
  merged: Model,
): SaveAttempt<Model> {
  const { values, version } = current;
  const readable = conflicts.filter(({ key }) => !unreadable.includes(key));

  return {
    values: { ...merged, ...pickConflicting(values, conflicts) },
    base: values,
    version,
    // Never as Unknown, which nobody typed.
    notUsed: pickConflicting(mine, readable),
    keepsOther: true,
  };
}
