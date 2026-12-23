/** How one value of a form is named, shown and compared. */
export interface FieldDescription<Value> {
  /** The label on screen: "Weight on the scale". */
  label: string;

  /** In a sentence: "the weight". */
  noun: string;

  /** "were changed" instead of "was changed". */
  plural?: boolean;

  /** The value in words, for questions about changes. By default the value itself. */
  show?: (value: Value) => string;

  /** When two values are the same, such as "1.5" and "1.50" grams. */
  same?: (first: Value, second: Value) => boolean;

  /** Never kept outside the form, not even while a sign-in is needed. */
  secret?: boolean;
}

/** In the order of the fields on screen. */
export type FieldDescriptions<Model> = {
  [Key in keyof Model & string]: FieldDescription<Model[Key]>;
};

export interface FieldConflict<Model> {
  key: keyof Model & string;
  label: string;
  noun: string;
  plural: boolean;
  mine: string;
  theirs: string;
  before: string;
}

export interface MergeInput<Model> {
  /** What the owner started from. */
  base: Model;
  mine: Model;
  theirs: Model;

  /** Sent earlier without an answer: when the other value is this one, it was the owner's own. */
  unconfirmed?: Model | null;
}

export function keysOf<Model>(fields: FieldDescriptions<Model>): (keyof Model & string)[] {
  return Object.keys(fields) as (keyof Model & string)[];
}

export function isSame<Model>(
  fields: FieldDescriptions<Model>,
  key: keyof Model & string,
  first: Model,
  second: Model,
): boolean {
  const same = fields[key].same ?? sameValue;

  return same(first[key], second[key]);
}

export function isSameRecord<Model>(
  fields: FieldDescriptions<Model>,
  first: Model,
  second: Model,
): boolean {
  return keysOf(fields).every((key) => isSame(fields, key, first, second));
}

/** The values of the fields in question. */
export function pickConflicting<Model>(
  values: Model,
  conflicts: readonly FieldConflict<Model>[],
): Partial<Model> {
  return Object.fromEntries(conflicts.map(({ key }) => [key, values[key]])) as Partial<Model>;
}

/** Names go without the spaces around them, also when the field was never left. */
export function trimmedValues<Model>(fields: FieldDescriptions<Model>, values: Model): Model {
  const entries = keysOf(fields).map((key) => {
    const value: unknown = values[key];
    const isText = typeof value === 'string' && !fields[key].secret;

    return [key, isText ? value.trim() : value];
  });

  return { ...values, ...Object.fromEntries(entries) };
}

/** Versions only go up. `null` is something new, without a version yet. */
export function isNewerVersion(version: number | null, than: number | null): boolean {
  return version !== null && (than === null || version > than);
}

/** Combines what only one side changed; what both changed differently is left to the owner. */
export function mergeChanges<Model>(
  fields: FieldDescriptions<Model>,
  { base, mine, theirs, unconfirmed }: MergeInput<Model>,
): { merged: Model; conflicts: FieldConflict<Model>[] } {
  const merged = { ...theirs };
  const conflicts: FieldConflict<Model>[] = [];

  for (const key of keysOf(fields)) {
    const isMineChanged = !isSame(fields, key, mine, base);
    const isOwnEarlierSave = !!unconfirmed && isSame(fields, key, theirs, unconfirmed);
    const isTheirsChanged = !isSame(fields, key, theirs, base) && !isOwnEarlierSave;

    if (!isMineChanged) {
      continue;
    }

    merged[key] = mine[key];

    if (isTheirsChanged && !isSame(fields, key, mine, theirs)) {
      const { label, noun, plural = false, show = showValue } = fields[key];

      conflicts.push({
        key,
        label,
        noun,
        plural,
        mine: show(mine[key]),
        theirs: show(theirs[key]),
        before: show(base[key]),
      });
    }
  }

  return { merged, conflicts };
}

/** "the name", "the name and the weight", "the name, the weight and the notes" */
export function joinNouns(nouns: readonly string[]): string {
  const last = nouns.at(-1) ?? '';

  return nouns.length < 2 ? last : `${nouns.slice(0, -1).join(', ')} and ${last}`;
}

export function capitalised(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function sameValue(first: unknown, second: unknown): boolean {
  return first === second || JSON.stringify(first) === JSON.stringify(second);
}

function showValue(value: unknown): string {
  return value === null || value === undefined || value === '' ? 'Unknown' : String(value);
}
