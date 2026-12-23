import type { TypedField } from '../../../../core/saves/typed-text';
import type { EditFormOptions } from './edit-form-types';
import { KeptIn, holdsFile } from './kept-values';
import { FieldDescription, isSame, keysOf } from './merge';

/**
 * The fields the owner changed, as text, in the order of the form. Nothing of a secret field, and
 * nothing at all from a form that keeps nothing, such as the one for changing the password. A
 * chosen file is its name in memory, and nothing in the browser's storage. Fields of a group with
 * words of its own are told as one, as in the question about two devices.
 */
export function typedFields<Model extends object, Saved>(
  { fields, groups = [], keepsNothing }: EditFormOptions<Model, Saved>,
  values: Model,
  base: Model,
  keptIn: KeptIn,
): TypedField[] {
  if (keepsNothing) {
    return [];
  }

  const changed = keysOf(fields).filter(
    (key) =>
      !fields[key].secret &&
      !isSame(fields, key, values, base) &&
      (keptIn === 'memory' || !holdsFile(values[key])),
  );

  return changed.flatMap((key): TypedField[] => {
    // A group's words could tell a secret, and know nothing about file names.
    const group = groups.find(
      ({ keys, show }) =>
        show &&
        keys.includes(key) &&
        keys.every((other) => !fields[other].secret && !holdsFile(values[other])),
    );

    if (!group?.show) {
      return typedField(fields[key], values[key]);
    }

    const isFirstOfGroup = key === changed.find((other) => group.keys.includes(other));

    return isFirstOfGroup ? [{ label: group.label, text: group.show(values) }] : [];
  });
}

/** Nothing for a chosen file without a name, such as a cropped picture. */
function typedField<Value>({ label, show }: FieldDescription<Value>, value: Value): TypedField[] {
  if (holdsFile(value)) {
    const names = fileNames(value);

    return names.length > 0 ? [{ label, text: names.join(', ') }] : [];
  }

  // An emptied field was changed too.
  const isEmpty = value === null || value === undefined || value === '';

  return [{ label, text: isEmpty ? '' : show ? show(value) : plainText(value) }];
}

function plainText(value: unknown): string {
  if (typeof value === 'boolean') {
    return value ? 'On' : 'Off';
  }

  return Array.isArray(value) ? value.join(', ') : String(value);
}

/** Also inside a list or an object. Never anything of their contents. */
function fileNames(value: unknown): string[] {
  if (value instanceof File) {
    return [value.name];
  }

  if (value instanceof FileList) {
    return Array.from(value, ({ name }) => name);
  }

  if (typeof value !== 'object' || value === null) {
    return [];
  }

  return Object.values(value).flatMap(fileNames);
}
