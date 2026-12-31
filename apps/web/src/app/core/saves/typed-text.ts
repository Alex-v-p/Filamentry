/*
 * What a closed form keeps as text, so that it can still be shown and copied when its record was
 * deleted meanwhile (docs/design/D0.md, "Open again" when the item is gone). It never holds a
 * password or a setup code: whoever makes it leaves those out.
 */

/** The record a change belongs to. */
export interface ItemRef {
  /** What it is, in the words of the screen: "model", "spool", "print". */
  noun: string;

  id: number | string;
}

/** One field that the owner changed: its label and what was typed. A file is its name. */
export interface TypedField {
  label: string;
  text: string;
}

export function itemKey({ noun, id }: ItemRef): string {
  return `${noun}:${id}`;
}

export function isItemRef(value: unknown): value is ItemRef {
  const item = value as Partial<ItemRef> | null;

  return typeof item?.noun === 'string' && ['number', 'string'].includes(typeof item.id);
}

export function areTypedFields(value: unknown): value is TypedField[] {
  return (
    Array.isArray(value) &&
    value.every(
      (field: Partial<TypedField> | null) =>
        typeof field?.label === 'string' && typeof field.text === 'string',
    )
  );
}

/** "Name: Cable comb", one field after the other, for the clipboard. */
export function typedAsText(fields: readonly TypedField[]): string {
  return fields.map(({ label, text }) => `${label}: ${text}`).join('\n');
}
