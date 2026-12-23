import { ApiProblem } from '../../../../core/api/problem';
import { KeptSave, keptProblem } from '../../../../core/saves/kept-save';
import { ClosedForm } from '../../../../core/saves/pending-saves';
import type { AnsweredQuestion } from './conflict-question';
import { EditFormOptions, LoadedRecord } from './edit-form-types';
import type { KeptKeys } from './form-keys';
import {
  FormDraft,
  KeptAttempt,
  KeptIn,
  draftOf,
  hasSecrets,
  keptAttempt,
  storedAttempt,
} from './kept-values';
import { capitalised } from './merge';
import type { OpenSave, SaveAttempt, SaveRun } from './save-run';
import { typedFields } from './typed-fields';

/** What a form needs to show itself again as it was closed. */
export interface FormContents<Model, Saved> {
  draft: FormDraft<Model>;

  /**
   * The save that was open, also when its result came since then: the form shows that result. After
   * a reload without `save`: see `ClosedForm.restoredSave`.
   */
  open: OpenSave<Model, Saved> | KeptAttempt<Model> | null;
}

/** A form with a save that isn't settled: without an answer, or not saved and not discarded. */
export interface UnsettledForm<Model, Saved> {
  values: Model;
  base: LoadedRecord<Model>;
  answered: AnsweredQuestion<Model> | null;
  missing: readonly string[];
  keys: KeptKeys;

  /** Null when the values are other ones by now than those that were sent. */
  open: OpenSave<Model, Saved> | null;

  /** Why it isn't saved; null when nobody knows whether it is. */
  problem: ApiProblem | null;
}

/** Everything `PendingSaves` needs to go on without the form, without its passwords. */
export function closedForm<Model extends object, Saved>(
  options: EditFormOptions<Model, Saved>,
  form: UnsettledForm<Model, Saved>,
  kept: KeptSave | null,
  released: () => void,
): ClosedForm<FormContents<Model, Saved>, Saved> {
  const { fields, whenClosed } = options;
  const { open, problem } = form;

  if (open && hasSecrets(fields, open.attempt.values)) {
    open.save.dropRequest();
  }

  return {
    ...wordsOf(options, form, 'memory'),
    reopen: whenClosed.reopen,
    contents: {
      draft: draftOf(fields, form, 'memory'),
      open: open && { ...open, attempt: keptAttempt(fields, open.attempt, 'memory') },
    },
    save: problem ? null : (open?.save ?? null),
    problem,
    saved: whenClosed.saved,
    released,
    kept,
  };
}

/** The same for a reload, as text. `address` is where the form is, unless it has one of its own. */
export function keptSaveOf<Model extends object, Saved>(
  options: EditFormOptions<Model, Saved>,
  form: UnsettledForm<Model, Saved>,
  address: string,
): KeptSave {
  const { fields, whenClosed } = options;
  const { open, problem, keys } = form;
  const shown = shownValues(form);
  const words = wordsOf(options, form, 'storage');

  return {
    ...words,
    doing: whenClosed.doing?.(shown) ?? `saving ${words.name}`,
    savedText: whenClosed.savedText?.(shown) ?? `${capitalised(words.name)} saved`,
    address: whenClosed.address ?? address,
    key: open?.save.key ?? keys.root,
    problem: problem && keptProblem(problem),
    contents: {
      draft: draftOf(fields, form, 'storage'),
      open: open && storedAttempt(fields, open.attempt),
    } satisfies FormContents<Model, Saved>,
  };
}

function shownValues<Model, Saved>({ open, values }: UnsettledForm<Model, Saved>): Model {
  return open?.attempt.values ?? values;
}

function wordsOf<Model extends object, Saved>(
  options: EditFormOptions<Model, Saved>,
  form: UnsettledForm<Model, Saved>,
  keptIn: KeptIn,
) {
  const { id, item, whenClosed } = options;
  const shown = shownValues(form);
  const name = whenClosed.name(shown);

  return {
    id,
    name,
    title: whenClosed.title?.(shown) ?? capitalised(name),
    about: whenClosed.about,
    item,
    changes: typedFields(options, form.values, form.base.values, keptIn),
  };
}

/**
 * Goes on with the save of the closed form. Returns why the values aren't saved, when that is all
 * there is to show.
 */
export function takeOver<Model extends object, Saved>(
  saveRun: SaveRun<Model, Saved>,
  start: Model,
  { contents, problem, restoredSave }: ClosedForm<FormContents<Model, Saved>, Saved>,
): ApiProblem | null {
  const { open } = contents;

  if (!open) {
    return problem;
  }

  const attempt = completeAttempt(start, open.attempt);

  if ('save' in open) {
    saveRun.resume({ attempt, save: open.save });
  } else if (restoredSave) {
    saveRun.resumeAfterReload({ attempt, save: restoredSave }, open.canRepeat);
  }

  return null;
}

/** What isn't kept, such as a password, is as in a form that just opened. */
function completeAttempt<Model>(start: Model, attempt: SaveAttempt<Model>): SaveAttempt<Model> {
  const { values, base, answered } = attempt;

  return {
    ...attempt,
    values: { ...start, ...values },
    base: { ...start, ...base },
    answered: answered && completeAnswer(start, answered),
  };
}

export function completeAnswer<Model>(
  start: Model,
  { question, otherKeys }: AnsweredQuestion<Model>,
): AnsweredQuestion<Model> {
  const { base, mine, current } = question;

  return {
    otherKeys,
    question: {
      ...question,
      base: { ...start, ...base },
      mine: { ...start, ...mine },
      current: { ...current, values: { ...start, ...current.values } },
    },
  };
}
