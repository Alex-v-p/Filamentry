import { ApiProblem } from '../../../../core/api/problem';
import { ClosedForm } from '../../../../core/saves/pending-saves';
import type { AnsweredQuestion } from './conflict-question';
import { EditFormOptions, LoadedRecord } from './edit-form-types';
import { FormDraft, draftOf, hasSecrets, keptAttempt } from './form-drafts';
import { capitalised } from './merge';
import { OpenSave, SaveAttempt, SaveRun } from './save-run';

/** What a form needs to show itself again as it was closed. */
export interface FormContents<Model, Saved> {
  draft: FormDraft<Model>;

  /** The save that was open, also when its result came since then: the form shows that result. */
  open: OpenSave<Model, Saved> | null;
}

interface FormAtClosing<Model, Saved> {
  values: Model;
  base: LoadedRecord<Model>;
  answered: AnsweredQuestion<Model> | null;
  open: OpenSave<Model, Saved> | null;

  /** Why it isn't saved, when no save is open. */
  problem: ApiProblem;

  released: () => void;
}

/** Everything `PendingSaves` needs to go on without the form, without its passwords. */
export function closedForm<Model extends object, Saved>(
  { id, fields, whenClosed }: EditFormOptions<Model, Saved>,
  { values, base, answered, open, problem, released }: FormAtClosing<Model, Saved>,
): ClosedForm<FormContents<Model, Saved>, Saved> {
  const shown = open?.attempt.values ?? values;
  const name = whenClosed.name(shown);

  if (open && hasSecrets(fields, open.attempt.values)) {
    open.save.dropRequest();
  }

  return {
    id,
    name,
    title: whenClosed.title?.(shown) ?? capitalised(name),
    about: whenClosed.about,
    reopen: whenClosed.reopen,
    contents: {
      draft: draftOf(fields, values, base, answered),
      open: open && { ...open, attempt: keptAttempt(fields, open.attempt) },
    },
    save: open?.save ?? null,
    problem: open ? null : problem,
    saved: whenClosed.saved,
    released,
  };
}

/**
 * Goes on where the closed form was, or the form before the sign-in. Returns why the values aren't
 * saved, when that is all there is to show.
 */
export function takeOver<Model extends object, Saved>(
  saveRun: SaveRun<Model, Saved>,
  start: Model,
  closed: ClosedForm<FormContents<Model, Saved>, Saved> | null,
  draft: FormDraft<Model> | null,
): ApiProblem | null {
  if (closed) {
    const { open } = closed.contents;

    if (open) {
      saveRun.resume({ ...open, attempt: completeAttempt(start, open.attempt) });
    }

    return open ? null : closed.problem;
  }

  if (draft?.save) {
    const { attempt, key, isUnanswered, canRepeat } = draft.save;

    saveRun.restore({ attempt: completeAttempt(start, attempt), key }, isUnanswered, canRepeat);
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
