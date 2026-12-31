import { afterRenderEffect } from '@angular/core';
import { FieldTree } from '@angular/forms/signals';

import { FieldDescriptions, joinNouns, keysOf } from './merge';

/** Also when "Show password" turned it into a text input. */
const SECRET_INPUTS = [
  'input[type=password]',
  'input[autocomplete$=password]',
  'input[autocomplete=one-time-code]',
].join();

/**
 * Marks every field that is shown in an input for a password or a code as `secret`, so that nobody
 * can forget it. These descriptions belong to one form. Call in an injection context.
 */
export function markSecretInputs<Model>(
  tree: FieldTree<Model>,
  fields: FieldDescriptions<Model>,
): void {
  afterRenderEffect({
    read: () => {
      for (const key of keysOf(fields)) {
        if (elementsOf(childOf(tree, key)).some(isSecretInput)) {
          fields[key].secret = true;
        }
      }
    },
  });
}

/** "Choose the file again", "Type the code and the password again"; null when nothing is missing. */
export function fillInAgainText<Model>(
  fields: FieldDescriptions<Model>,
  missing: readonly string[],
): string | null {
  const keys = keysOf(fields).filter((key) => missing.includes(key));
  const nounsOf = (isSecret: boolean) =>
    joinNouns(
      keys.filter((key) => !!fields[key].secret === isSecret).map((key) => fields[key].noun),
    );
  const files = nounsOf(false);
  const secrets = nounsOf(true);

  if (files && secrets) {
    return `Choose ${files} and type ${secrets} again`;
  }

  return files ? `Choose ${files} again` : secrets ? `Type ${secrets} again` : null;
}

function isSecretInput(element: HTMLElement): boolean {
  return element.matches(SECRET_INPUTS) || element.querySelector(SECRET_INPUTS) !== null;
}

/** The controls of a field, and of the parts of its value. */
function elementsOf(tree: FieldTree<unknown> | undefined): HTMLElement[] {
  // A part without a value has no field.
  if (!tree) {
    return [];
  }

  const state = tree();
  const value = state.value();
  const isPlain = value != null && Object.getPrototypeOf(value) === Object.prototype;
  const parts = isPlain ? Object.keys(value as object) : [];

  return [
    ...state.formFieldBindings().map(({ element }) => element),
    ...parts.flatMap((part) => elementsOf(childOf(tree, part))),
  ];
}

function childOf(tree: FieldTree<unknown>, key: string): FieldTree<unknown> | undefined {
  return (tree as unknown as Record<string, FieldTree<unknown> | undefined>)[key];
}
