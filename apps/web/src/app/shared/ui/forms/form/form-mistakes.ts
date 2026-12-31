import { Signal, WritableSignal, computed, signal } from '@angular/core';
import {
  FieldState,
  FieldTree,
  SchemaPath,
  SchemaPathTree,
  validate,
} from '@angular/forms/signals';

import { ApiProblem } from '../../../../core/api/problem';
import { FieldMistake, TypedMistake } from '../fields/field-base';
import { FieldRefusals, FormMistake } from './edit-form-types';
import { FieldDescriptions, isSame, keysOf } from './merge';
import type { SaveAttempt } from './save-run';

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
      const byField = keys.flatMap((key) => {
        const messages = problem.fieldErrors.filter((error) => error.field === key);

        const message = messages.map((error) => error.message).join(' ');

        return message ? [[key, { message }]] : [];
      });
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
  return typedMistakeOf(tree, key) !== undefined;
}

/** What is in the field when it can't be read as a value, in quotes: “12,5,5”. Null when it can. */
export function unreadableText<Model>(tree: FieldTree<Model>, key: string): string | null {
  const mistake = typedMistakeOf(tree, key);

  return mistake ? `“${mistake.typed}”` : null;
}

function typedMistakeOf<Model>(tree: FieldTree<Model>, key: string): TypedMistake | undefined {
  return stateOf(tree, key)
    .errorSummary()
    .find((error): error is typeof error & TypedMistake => 'typed' in error);
}

/**
 * Whether the fields have a mistake that counts for the answer to a question. One in a value that
 * the other one replaces doesn't matter any more.
 */
export function hasMistakesWith<Model>(
  { values, answered }: SaveAttempt<Model>,
  fields: FieldDescriptions<Model>,
  tree: FieldTree<Model>,
): boolean {
  if (!answered?.otherKeys.length) {
    return tree().invalid();
  }

  const { question, otherKeys } = answered;
  const replaced = new Set<string>(otherKeys);

  return keysOf(fields)
    .filter((key) => !replaced.has(key))
    .filter((key) => isSame(fields, key, values, question.mine) || hasUnreadableText(tree, key))
    .some((key) => stateOf(tree, key).errorSummary().length > 0);
}

/** Runs the checks on other values than those in the fields, which stay as they are. */
export function acceptsValues<Model>(
  tree: FieldTree<Model>,
  model: WritableSignal<Model>,
  values: Model,
): boolean {
  const typed = model();

  model.set(values);

  // A text that can't be read belongs to the field, not to these values.
  const hasMistakes = tree()
    .errorSummary()
    .some((error) => !('typed' in error));

  model.set(typed);

  return !hasMistakes;
}

/** All applicable mistakes, in the order on screen. */
export function formMistakes<Model>(
  tree: FieldTree<Model>,
  fields: FieldDescriptions<Model>,
): Signal<FormMistake[]> {
  return computed(() =>
    keysOf(fields)
      .flatMap((key) => describeMistake(stateOf(tree, key), fields[key].label, key))
      .sort(byPlaceOnScreen),
  );
}

function describeMistake(state: FieldState<unknown>, label: string, key: string): FormMistake[] {
  return state.errorSummary().map((error) => {
    const field = error.fieldTree();
    const summary = (error as FieldMistake).summary ?? asPartOfLine(error.message ?? '');

    return {
      field: key,
      message: error.message,
      text: `${label}: ${summary}`,
      element: field.formFieldBindings()[0]?.element ?? null,
      focus: () => field.focusBoundControl(),
    };
  });
}

function stateOf<Model>(tree: FieldTree<Model>, key: string): FieldState<unknown> {
  return (tree as unknown as Record<string, () => FieldState<unknown>>)[key]();
}

/** "Enter the weight." becomes "enter the weight" after the label. */
function asPartOfLine(message: string): string {
  return message.charAt(0).toLowerCase() + message.slice(1).replace(/\.$/, '');
}

function byPlaceOnScreen(first: FormMistake, second: FormMistake): number {
  if (!first.element || !second.element || first.element === second.element) {
    return 0;
  }

  const position = first.element.compareDocumentPosition(second.element);

  return position & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
}
