import type { TypedField } from '../../../../core/saves/typed-text';
import type { EditFormOptions } from './edit-form-types';
import type { KeptIn } from './kept-values';
import { isSame, keysOf } from './merge';

/**
 * The fields the owner changed, as text, in the order of the form. Nothing of a secret field, and
 * nothing at all from a form that keeps nothing, such as the one for changing the password. A
 * chosen file is its name in memory, and nothing in the browser's storage.
 */
export function typedFields<Model extends object, Saved>(
  { fields, keepsNothing }: EditFormOptions<Model, Saved>,
  values: Model,
  base: Model,
  keptIn: KeptIn,
): TypedField[] {
  if (keepsNothing) {
    return [];
  }

  return keysOf(fields)
    .filter((key) => !fields[key].secret && !isSame(fields, key, values, base))
    .filter((key) => keptIn === 'memory' || fileNames(values[key]).length === 0)
    .map((key) => {
      const { label, show } = fields[key];
      const value = values[key];
      const files = fileNames(value);

      if (files.length > 0) {
        return { label, text: files.join(', ') };
      }

      // An emptied field was changed too.
      const isEmpty = value === null || value === undefined || value === '';

      return { label, text: isEmpty ? '' : show ? show(value) : plainText(value) };
    });
}

function plainText(value: unknown): string {
  if (typeof value === 'boolean') {
    return value ? 'On' : 'Off';
  }

  return Array.isArray(value) ? value.join(', ') : String(value);
}

/** Also inside a list or an object, such as several photos. Never anything of their contents. */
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
