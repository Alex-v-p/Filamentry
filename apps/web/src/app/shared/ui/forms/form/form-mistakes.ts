import { Signal, computed, signal } from '@angular/core';
import {
  FieldState,
  FieldTree,
  SchemaPath,
  SchemaPathTree,
  validate,
} from '@angular/forms/signals';

import { ApiProblem } from '../../../../core/api/problem';
import { FieldMistake } from '../fields/field-base';
import { FieldRefusals, FormMistake } from './edit-form-types';
import { FieldDescriptions, isSame, keysOf } from './merge';

interface Refusal<Model> {
  mistake: Pick<FieldMistake, 'message' | 'summary'>;

  /** The values it was about: it is gone as soon as that value changes. */
  refused: Model;
}

/** Mistakes that only the server can find, such as a name that is taken. */
export function createRefusals<Model>(fields: FieldDescriptions<Model>, values: Signal<Model>) {
  const keys = keysOf(fields);
  const refusals = signal<Partial<Record<string, Refusal<Model>>>>({});

  return {
    clear: () => refusals.set({}),

    /** Returns whether the problem was about fields of this form. */
    take(problem: ApiProblem, explained: FieldRefusals<Model> | null): boolean {
      const byField = problem.fieldErrors.map(({ field, message }) => [field, { message }]);
      const found: Record<string, Refusal<Model>['mistake']> = {
        ...Object.fromEntries(byField),
        ...explained,
      };
      const known = keys.filter((key) => found[key]);

      refusals.set(
        Object.fromEntries(known.map((key) => [key, { mistake: found[key], refused: values() }])),
      );

      return known.length > 0;
    },

    /** Adds them to the rules of the form. */
    addRules(path: SchemaPathTree<Model>): void {
      for (const key of keys) {
        const fieldPath = (path as unknown as Record<string, SchemaPath<unknown>>)[key];

        validate(fieldPath, (): FieldMistake | null => {
          const refusal = refusals()[key];
          const isStillThere = !!refusal && isSame(fields, key, refusal.refused, values());

          return isStillThere ? { kind: 'refused', ...refusal.mistake } : null;
        });
      }
    },
  };
}

/** Typed text without a usable value: the value looks unchanged, but there is work to lose. */
export function hasUnreadableText<Model>(tree: FieldTree<Model>, key: string): boolean {
  return stateOf(tree, key)
    .errorSummary()
    .some((error) => 'typed' in error);
}

/** What is in the field when it can't be read as a value, in quotes: “12,5,5”. Null when it can. */
export function unreadableText<Model>(tree: FieldTree<Model>, key: string): string | null {
  if (!hasUnreadableText(tree, key)) {
    return null;
  }

  // The field keeps the text to itself: its mistake only says what is wrong with it.
  const inputs = stateOf(tree, key)
    .formFieldBindings()
    .flatMap(({ element }) => [...element.querySelectorAll('input')]);
  const text = inputs.map(({ value }) => value).filter((value) => value !== '');

  return `“${text.join(' ')}”`;
}

/** Whether one of these fields has a mistake. */
export function haveMistakes<Model>(tree: FieldTree<Model>, keys: readonly string[]): boolean {
  return keys.some((key) => stateOf(tree, key).errorSummary().length > 0);
}

/** The first mistake of every field, in the order on screen. */
export function formMistakes<Model>(
  tree: FieldTree<Model>,
  fields: FieldDescriptions<Model>,
): Signal<FormMistake[]> {
  return computed(() =>
    keysOf(fields)
      .flatMap((key) => describeMistake(stateOf(tree, key), fields[key].label))
      .sort(byPlaceOnScreen),
  );
}

function describeMistake(state: FieldState<unknown>, label: string): FormMistake[] {
  const error = state.errorSummary()[0];

  if (!error) {
    return [];
  }

  const field = error.fieldTree();
  const summary = (error as FieldMistake).summary ?? asPartOfLine(error.message ?? '');

  return [
    {
      text: `${label}: ${summary}`,
      element: field.formFieldBindings()[0]?.element ?? null,
      focus: () => field.focusBoundControl(),
    },
  ];
}

function stateOf<Model>(tree: FieldTree<Model>, key: string): FieldState<unknown> {
  return (tree as unknown as Record<string, () => FieldState<unknown>>)[key]();
}

/** "Enter the weight." becomes "enter the weight" after the label. */
function asPartOfLine(message: string): string {
  return message.charAt(0).toLowerCase() + message.slice(1).replace(/\.$/, '');
}

function byPlaceOnScreen(first: FormMistake, second: FormMistake): number {
  if (!first.element || !second.element) {
    return 0;
  }

  const position = first.element.compareDocumentPosition(second.element);

  return position & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
}
