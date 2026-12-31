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

/**
 * Fields that only make sense together, such as a start and its end. They count as one field when
 * two devices changed them, so that no mix is saved that nobody entered.
 *
 * Parts that are one value already count as one, without a group: a day with its time, a colour with
 * its code, the rows of a list. So a form with hours per kind of day has a field for each kind.
 */
export interface FieldGroup<Model> {
  keys: readonly (keyof Model & string)[];

  /** What the group is called: "Hours". */
  label: string;

  /** In a sentence: "the hours". */
  noun: string;

  /** "were changed" instead of "was changed". */
  plural?: boolean;

  /** All its values in words, "18:00 to 09:00". By default every field with its label. */
  show?: (values: Model) => string;
}

/** The fields of a form, and which of them belong together. */
export interface FormShape<Model> {
  fields: FieldDescriptions<Model>;
  groups?: readonly FieldGroup<Model>[];
}

/** One field, or one group, that both sides changed. */
export interface FieldConflict<Model> {
  /** The first field. */
  key: keyof Model & string;

  /** Every field of the group; one for a field on its own. */
  keys: readonly (keyof Model & string)[];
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
}

export interface MergedChanges<Model> {
  merged: Model;

  /** The fields that the owner changed, with everything in the same group. */
  ownKeys: (keyof Model & string)[];
  conflicts: FieldConflict<Model>[];
}

export function keysOf<Model>(fields: FieldDescriptions<Model>): (keyof Model & string)[] {
  return Object.keys(fields) as (keyof Model & string)[];
}

/** A copy for one form, which can still mark some of them as secret. */
export function ownDescriptions<Model>(fields: FieldDescriptions<Model>): FieldDescriptions<Model> {
  const copies = keysOf(fields).map((key) => [key, { ...fields[key] }]);

  return Object.fromEntries(copies) as FieldDescriptions<Model>;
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

export function pickValues<Model>(
  values: Model,
  keys: readonly (keyof Model & string)[],
): Partial<Model> {
  return Object.fromEntries(keys.map((key) => [key, values[key]])) as Partial<Model>;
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

/**
 * Combines what only one side changed; what both changed differently is left to the owner. A group
 * is taken as a whole from one side.
 */
export function mergeChanges<Model>(
  shape: FormShape<Model>,
  { base, mine, theirs }: MergeInput<Model>,
): MergedChanges<Model> {
  const merged = { ...theirs };
  const ownKeys: (keyof Model & string)[] = [];
  const conflicts: FieldConflict<Model>[] = [];

  for (const group of groupsOf(shape)) {
    const { keys, label, noun, plural = false } = group;
    const isSameGroup = (first: Model, second: Model) =>
      keys.every((key) => isSame(shape.fields, key, first, second));

    if (isSameGroup(mine, base)) {
      continue;
    }

    ownKeys.push(...keys);
    Object.assign(merged as object, pickValues(mine, keys));

    if (!isSameGroup(theirs, base) && !isSameGroup(mine, theirs)) {
      conflicts.push({
        key: keys[0],
        keys,
        label,
        noun,
        plural,
        mine: showGroup(shape, group, mine),
        theirs: showGroup(shape, group, theirs),
        before: showGroup(shape, group, base),
      });
    }
  }

  return { merged, ownKeys, conflicts };
}

/** The owner's side of a conflict, with the text of fields that can't be read as it was typed. */
export function showTyped<Model>(
  { fields }: FormShape<Model>,
  { keys, mine }: FieldConflict<Model>,
  values: Model,
  unreadableText: (key: string) => string | null,
): string {
  if (keys.every((key) => unreadableText(key) === null)) {
    return mine;
  }

  return showFields(fields, keys, (key) => unreadableText(key) ?? showField(fields, key, values));
}

/** Every field is in one group; most are alone in theirs. In the order of the fields on screen. */
function groupsOf<Model>({ fields, groups = [] }: FormShape<Model>): readonly FieldGroup<Model>[] {
  return keysOf(fields).flatMap((key): FieldGroup<Model>[] => {
    const group = groups.find(({ keys }) => keys.includes(key));

    if (!group) {
      const { label, noun, plural } = fields[key];

      return [{ keys: [key], label, noun, plural }];
    }

    return group.keys[0] === key ? [group] : [];
  });
}

function showGroup<Model>(
  { fields }: FormShape<Model>,
  { keys, show }: FieldGroup<Model>,
  values: Model,
): string {
  return show?.(values) ?? showFields(fields, keys, (key) => showField(fields, key, values));
}

/** "359 g", or for more fields "Total: 359 g, Print time: 2 h". */
function showFields<Model>(
  fields: FieldDescriptions<Model>,
  keys: readonly (keyof Model & string)[],
  show: (key: keyof Model & string) => string,
): string {
  return keys.length === 1
    ? show(keys[0])
    : keys.map((key) => `${fields[key].label}: ${show(key)}`).join(', ');
}

function showField<Model>(
  fields: FieldDescriptions<Model>,
  key: keyof Model & string,
  values: Model,
): string {
  const { show = showValue } = fields[key];

  return show(values[key]);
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
  return first === second || sortedJson(first) === sortedJson(second);
}

/** The order in which the parts of a value were written makes no difference. */
function sortedJson(value: unknown): string {
  return JSON.stringify(value, (_, part: unknown) => {
    const hasParts = part !== null && typeof part === 'object' && !Array.isArray(part);

    return hasParts ? Object.fromEntries(Object.entries(part).sort(byName)) : part;
  });
}

function byName([first]: [string, unknown], [second]: [string, unknown]): number {
  return first < second ? -1 : 1;
}

function showValue(value: unknown): string {
  return value === null || value === undefined || value === '' ? 'Unknown' : String(value);
}
