import type { FormContents } from './closed-form';
import type { FormDraft } from './kept-values';

type Parts = Record<string, unknown>;

/**
 * Whether what was kept still fits the form. It can be damaged, or from before an update of the app
 * that changed the form. `start` holds the values of a form that just opened.
 */
export function isDraftFor<Model>(start: Model, draft: unknown): draft is FormDraft<Model> {
  if (!isObject(draft)) {
    return false;
  }

  const { values, base, version, answered, missing, keys } = draft;

  return (
    fits(values, start) &&
    fits(base, start) &&
    isVersion(version) &&
    isListOfTexts(missing) &&
    isObject(keys) &&
    typeof keys['root'] === 'string' &&
    isListOfTexts(keys['ended']) &&
    (answered === null || isAnswerFor(start, answered))
  );
}

export function areContentsFor<Model, Saved>(
  start: Model,
  contents: unknown,
): contents is FormContents<Model, Saved> {
  if (!isObject(contents) || !isDraftFor(start, contents['draft'])) {
    return false;
  }

  const { open } = contents;

  return open === null || (isObject(open) && isAttemptFor(start, open['attempt']));
}

function isAttemptFor(start: unknown, attempt: unknown): boolean {
  return (
    isObject(attempt) &&
    fits(attempt['values'], start) &&
    fits(attempt['base'], start) &&
    isVersion(attempt['version']) &&
    (attempt['notUsed'] === null || fits(attempt['notUsed'], start)) &&
    (attempt['answered'] === null || isAnswerFor(start, attempt['answered']))
  );
}

function isAnswerFor(start: unknown, answered: unknown): boolean {
  if (!isObject(answered) || !isObject(answered['question'])) {
    return false;
  }

  const { base, mine, current, conflicts, unreadable } = answered['question'];
  const isField = (key: unknown) => typeof key === 'string' && key in (start as object);

  return (
    Array.isArray(answered['otherKeys']) &&
    answered['otherKeys'].every(isField) &&
    fits(base, start) &&
    fits(mine, start) &&
    isObject(current) &&
    isVersion(current['version']) &&
    fits(current['values'], start) &&
    isListOfTexts(unreadable) &&
    Array.isArray(conflicts) &&
    conflicts.every(
      (conflict) =>
        isObject(conflict) && Array.isArray(conflict['keys']) && conflict['keys'].every(isField),
    )
  );
}

/** Parts of the model, each of the same kind as at the start. */
function fits(values: unknown, start: unknown): boolean {
  return (
    isObject(values) &&
    Object.entries(values).every(([key, value]) => isLike(value, (start as Parts)[key]))
  );
}

/** An empty value says nothing about its kind. */
function isLike(value: unknown, example: unknown): boolean {
  if (value == null || example == null) {
    return true;
  }

  if (Array.isArray(example) || Array.isArray(value)) {
    return (
      Array.isArray(value) &&
      Array.isArray(example) &&
      (example.length === 0 || value.every((item) => isLike(item, example[0])))
    );
  }

  if (isObject(example) && isObject(value)) {
    return Object.keys(example).every((key) => isLike(value[key], example[key]));
  }

  return typeof value === typeof example;
}

function isVersion(value: unknown): boolean {
  return value === null || typeof value === 'number';
}

function isListOfTexts(value: unknown): boolean {
  return Array.isArray(value) && value.every((item) => typeof item === 'string');
}

function isObject(value: unknown): value is Parts {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
