import { DestroyRef, computed, effect, inject, signal, untracked } from '@angular/core';
import { form } from '@angular/forms/signals';

import { ApiProblem } from '../../../../core/api/problem';
import { ServerClock } from '../../../../core/format/server-clock';
import { PendingSaves } from '../../../../core/saves/pending-saves';
import { needsSignIn, neverArrived } from '../../../../core/saves/save-rules';
import { OpenSurface, UnsavedChanges } from '../../surface';
import {
  ConflictQuestion,
  CurrentRecord,
  EditFormOptions,
  LoadedRecord,
  SaveOutcome,
} from './edit-form-types';
import { FormContents, UnsettledForm, completeAnswer, takeOver } from './closed-form';
import {
  AnsweredQuestion,
  NewerVersionQuestion,
  OpenQuestion,
  answerWith,
  attemptAfterMistakes,
  attemptFor,
  keepsOther,
  questionAbout,
} from './conflict-question';
import { FormDrafts } from './form-drafts';
import {
  acceptsValues,
  createRefusals,
  formMistakes,
  hasMistakesWith,
  hasUnreadableText,
  unreadableText,
} from './form-mistakes';
import { keepForm } from './keep-form';
import { areContentsFor, isDraftFor } from './kept-shape';
import { withDraft } from './kept-values';
import {
  capitalised,
  isNewerVersion,
  isSame,
  isSameRecord,
  joinNouns,
  keysOf,
  ownDescriptions,
  showTyped,
  trimmedValues,
} from './merge';
import { SaveAttempt, SaveResult, SaveRun } from './save-run';
import { fillInAgainText, markSecretInputs } from './secret-fields';

const SLOW_AFTER_MS = 10_000;

type Failed<Model, Saved> = Extract<SaveResult<Model, Saved>, { kind: 'failed' }>;

/**
 * One form from open to saved (P7), on top of Angular's signal forms. Bind `fields.name` with
 * `[formField]` and the form with `<form [appEditForm]>`, which adds the keys and the focus. Call
 * in an injection context.
 *
 * The fields only change when a save succeeded, so a failure never loses what was typed. While a
 * save has no answer they are locked, and closing the form asks nothing: `PendingSaves` goes on with
 * it, and the same form opened again takes over from there.
 */
export function createEditForm<Model extends object, Saved = unknown>(
  givenOptions: EditFormOptions<Model, Saved>,
) {
  const options = { ...givenOptions, fields: ownDescriptions(givenOptions.fields) };
  const { id, subject = '', whatStays } = options;
  const keys = keysOf(options.fields);
  const drafts = inject(FormDrafts);
  const serverClock = inject(ServerClock);
  const pending = inject(PendingSaves);

  const base = signal<LoadedRecord<Model>>(options.record);
  const model = signal<Model>(options.record.values);

  const asked = signal<OpenQuestion<Model> | null>(null);
  const newer = signal<CurrentRecord<Model> | null>(null);

  /** The answer whose save found a mistake: the next save still carries it out. */
  const unsentAnswer = signal<AnsweredQuestion<Model> | null>(null);
  const attempts = signal(0);
  const lateMistakes = signal(0);
  const slow = signal(false);
  const problem = signal<ApiProblem | null>(null);
  const gone = signal(false);
  const savedAt = signal<string | null>(null);

  /** Its values are from a form that was closed and aren't saved, so there is something to lose. */
  const reopened = signal(false);

  /** Fields whose value wasn't kept while the form was gone. */
  const notKept = signal<readonly string[]>([]);

  const refusals = createRefusals(options.fields, model);
  const saveRun = new SaveRun<Model, Saved>(options, pending, {
    ended: showResult,
    combined: (attempt) => {
      // The question stays until its answer is saved, and the fields as they were typed with it.
      if (!asked() && !attempt.answered) {
        startFromCombined(attempt);
      }
    },
    accepts: (values) => acceptsValues(fields, model, values),
  });
  const { saving, noAnswer } = saveRun;
  let lastField: HTMLElement | null = null;

  const fields = form(model, (path) => {
    options.rules?.(path);
    refusals.addRules(path);
  });

  const changedKeys = computed(() =>
    keys.filter(
      (key) =>
        !isSame(options.fields, key, model(), base().values) || hasUnreadableText(fields, key),
    ),
  );

  const trimmed = computed(() => trimmedValues(options.fields, model()));

  const changed = computed(
    () => changedKeys().length > 0 || reopened() || noAnswer() || unsentAnswer() !== null,
  );

  const missing = computed(() =>
    keys.filter(
      (key) =>
        notKept().includes(key) && isSame(options.fields, key, model(), options.record.values),
    ),
  );

  /** What has to survive the form and a reload; null when there is nothing to settle. */
  const unsettled = computed<UnsettledForm<Model, Saved> | null>(() => {
    const open = saveRun.open();
    const refused = saveRun.refused();
    const isUnsaved = changed() && (refused !== null || reopened());

    if (gone() || saveRun.isForgotten() || (!open && !isUnsaved)) {
      return null;
    }

    const isAsSent = !!refused && isSameRecord(options.fields, trimmed(), refused.attempt.values);
    const problemNow = isAsSent ? refused.problem : (problem() ?? neverArrived());

    return {
      values: model(),
      base: base(),
      answered: unsentAnswer(),
      missing: missing(),
      keys: saveRun.keys.keep(),
      open: open ?? (isAsSent ? refused : null),
      problem: open ? null : problemNow,
    };
  });

  const changedNouns = computed(() => changedKeys().map((key) => options.fields[key].noun));

  /** "You changed the name and the weight of Black E." */
  const unsavedSentence = computed(() => {
    // Without an answer the values are kept, and a record that is gone can't be saved any more.
    if (!changed() || noAnswer() || gone()) {
      return null;
    }

    if (changedNouns().length === 0) {
      return `${capitalised(options.whenClosed.name(model()))} isn’t saved.`;
    }

    const about = subject ? ` of ${subject}` : '';
    const sentence = `You changed ${joinNouns(changedNouns())}${about}.`;

    return whatStays ? `${sentence} ${whatStays}` : sentence;
  });

  const changedElsewhere = computed<NewerVersionQuestion<Model> | null>(() => {
    const current = newer();

    if (!current || options.neverCombines) {
      return null;
    }

    const question = questionAbout(options, {
      base: base().values,
      mine: trimmed(),
      current,
      unreadable: [],
    });

    return question.conflicts.length > 0 ? question : null;
  });

  /** Nothing may replace the values of a save that is still open. */
  const isOpen = () => saving() || noAnswer();

  function startFrom(record: LoadedRecord<Model>): void {
    base.set({ values: record.values, version: record.version });
    model.set(record.values);
    fields().reset();
    refusals.clear();
    problem.set(null);
    newer.set(null);
    asked.set(null);
    unsentAnswer.set(null);
    notKept.set([]);
    reopened.set(false);
    saveRun.startOver();
  }

  /** The newest version, with what the owner changed on top of it. */
  function startFromCombined(attempt: SaveAttempt<Model>): void {
    asked.set(null);
    newer.set(null);
    unsentAnswer.set(attempt.answered);
    base.set({ values: attempt.base, version: attempt.version });
    model.set(attempt.values);
  }

  function load(record: LoadedRecord<Model>): void {
    if (!isOpen()) {
      startFrom(record);
    }
  }

  function ask(question: NewerVersionQuestion<Model>): void {
    const unreadable = keys.filter(
      (key) => hasUnreadableText(fields, key) || question.unreadable.includes(key),
    );

    // An unreadable text is a change too, although its value looks unknown.
    const conflicts = question.conflicts.map((conflict) => ({
      ...conflict,
      mine: showTyped(options, conflict, question.mine, (key) => unreadableText(fields, key)),
    }));

    asked.set({ ...question, conflicts, typed: model(), unreadable });
  }

  function dismissQuestion(): void {
    if (!saving()) {
      asked.set(null);
      problem.set(null);
    }
  }

  /** A question gives way to the mistakes: they are in the fields. */
  function showMistakes(): SaveOutcome {
    asked.set(null);
    attempts.update((count) => count + 1);

    return 'invalid';
  }

  function showGone(): SaveOutcome {
    gone.set(true);
    asked.set(null);
    newer.set(null);
    reopened.set(false);

    return 'gone';
  }

  function fail(failure: ApiProblem): SaveOutcome {
    if (failure.status === 404 && base().version !== null) {
      return showGone();
    }

    if (refusals.take(failure, options.explain?.(failure) ?? null)) {
      // A server can reject a known field and a nested row (or the action itself) together.
      const other = failure.issues.filter(
        (issue) => issue.kind === 'warning' || !keys.some((key) => key === issue.field),
      );
      if (other.length) {
        problem.set(
          new ApiProblem({
            ...failure,
            fieldErrors: [],
            context: { ...failure.context, issues: other },
          }),
        );
      }

      return showMistakes();
    }

    problem.set(failure);
    return 'failed';
  }

  function showResult(result: SaveResult<Model, Saved>, isLate: boolean): SaveOutcome {
    if (result.kind === 'saved') {
      return showSaved(result);
    }

    if (result.kind === 'removed') {
      return showGone();
    }

    if (result.kind === 'asking') {
      ask(result.question);
      return 'asking';
    }

    const outcome =
      result.kind === 'mistakes' ? showCombined(result.attempt) : failWith(result, isLate);

    if (outcome === 'invalid' && isLate) {
      lateMistakes.update((count) => count + 1);
    }

    return outcome;
  }

  /** The combined values have a mistake, so they are in the fields now and nothing was sent. */
  function showCombined(attempt: SaveAttempt<Model>): SaveOutcome {
    startFromCombined(attempt);

    return showMistakes();
  }

  function failWith(
    { problem: failure, next }: Failed<Model, Saved>,
    isLate: boolean,
  ): SaveOutcome {
    if (next?.answered) {
      ask(next.answered.question);
    } else if (next) {
      startFromCombined(next);
    }

    // The form opened again after signing in: that reason is over.
    if (isLate && needsSignIn(failure) && drafts.isSignedIn()) {
      return 'failed';
    }

    return fail(failure);
  }

  function showSaved({
    saved,
    attempt,
  }: Extract<SaveResult<Model, Saved>, { kind: 'saved' }>): SaveOutcome {
    startFrom(options.readSaved?.(saved) ?? attempt);
    savedAt.set(new Date(Date.now() + serverClock.offsetMs()).toISOString());

    // The page says "Kept the value from the other device" instead of what `onSaved` says.
    if (attempt.answered && keepsOther(attempt.answered)) {
      options.onKeptOther?.();
      return 'kept_other';
    }

    options.onSaved?.(saved);

    return 'saved';
  }

  async function save(overrideTokens?: string[]): Promise<SaveOutcome> {
    if (isOpen()) {
      return saveRun.sendAgain();
    }

    // The server gets to judge again: a name that was taken may be free by now.
    refusals.clear();
    problem.set(null);

    if (fields().invalid()) {
      return showMistakes();
    }

    const answered = unsentAnswer();

    if (answered) {
      return saveRun.run(attemptAfterMistakes(options, answered, trimmed()));
    }

    const { values, version } = base();

    return saveRun.run({
      values: trimmed(),
      ...(overrideTokens?.length && { overrideTokens }),
      base: values,
      version,
      notUsed: null,
      answered: null,
    });
  }

  async function answer(choice: 'mine' | 'other'): Promise<SaveOutcome> {
    const question = asked();

    // The buttons only offer the same choice again.
    if (isOpen()) {
      return saveRun.sendAgain();
    }

    if (!question) {
      return 'busy';
    }

    refusals.clear();
    problem.set(null);

    const attempt = attemptFor(options, answerWith(question, choice));

    if (hasMistakesWith(attempt, options.fields, fields)) {
      return showMistakes();
    }

    // Also sent when nothing changed: the server writes the value that wasn't used to Activity.
    return acceptsValues(fields, model, attempt.values)
      ? saveRun.run(attempt)
      : showCombined(attempt);
  }

  /** Goes on with what was kept of this form: after closing, a reload or a sign-in. */
  function goOnWithKept(): void {
    if (changed() || saveRun.open()) {
      return;
    }

    const { values } = options.record;
    const draft = drafts.take(id, (kept) => isDraftFor(values, kept));
    const closed = pending.take<FormContents<Model, Saved>, Saved>(id, (contents) =>
      areContentsFor(values, contents),
    );
    const kept = closed?.contents.draft ?? draft;

    if (!kept) {
      return;
    }

    const start = withDraft(options.record, kept, !!closed?.contents.open);

    base.set(start.base);
    model.set(start.values);
    newer.set(start.newer);
    unsentAnswer.set(kept.answered && completeAnswer(values, kept.answered));
    notKept.set(kept.missing);
    saveRun.keys.goOnWith(kept.keys);

    if (closed) {
      reopened.set(true);

      if (closed.kept) {
        keeping.tookOver();
      }

      problem.set(takeOver(saveRun, values, closed));
    }
  }

  /** "Sign in again" was answered: that the session had ended is no longer why it isn't saved. */
  function forgetSignInProblem(): void {
    const reason = problem();

    if (reason && needsSignIn(reason)) {
      problem.set(null);
    }
  }

  // Again when the owner signs in later: nothing typed shows before that.
  effect(() => {
    if (drafts.isSignedIn()) {
      pending.restored();
      untracked(() => {
        forgetSignInProblem();
        goOnWithKept();
      });
    }
  });

  const isStillHeld = drafts.followHeldPage();

  // Before the drafts: what the owner chose to lose may not come back after signing in.
  effect(() => {
    if (saveRun.isForgotten()) {
      untracked(() => {
        saveRun.release();

        // A page that was held for "Sign in again" keeps what was typed.
        if (!isStillHeld()) {
          startFrom(base());
        }
      });
    }
  });

  const keeping = keepForm(options, {
    unsettled,
    unsent: computed(() =>
      changed() && !unsettled()
        ? {
            values: model(),
            base: base(),
            answered: unsentAnswer(),
            missing: missing(),
            keys: saveRun.keys.keep(),
          }
        : null,
    ),
  });

  effect(() => {
    if (changed()) {
      savedAt.set(null);
    }
  });

  effect(() => {
    const typed = asked()?.typed;

    if (typed && !isSameRecord(options.fields, typed, model())) {
      dismissQuestion();
    }
  });

  effect((onCleanup) => {
    slow.set(false);

    if (saving()) {
      const timer = setTimeout(() => slow.set(true), SLOW_AFTER_MS);

      onCleanup(() => clearTimeout(timer));
    }
  });

  const editForm = {
    subject,

    /** The tree of Angular's signal forms. */
    fields,
    fieldCount: keys.length,
    values: model.asReadonly(),

    /** Different from what was loaded; putting the old value back means nothing changed. */
    changed,
    changedNouns,

    attempts: attempts.asReadonly(),
    mistakes: formMistakes(fields, options.fields),

    saving,
    noAnswer,
    lateMistakes: lateMistakes.asReadonly(),

    /** "This is taking longer than usual." */
    slow: slow.asReadonly(),
    problem: problem.asReadonly(),
    fillInAgain: computed(() => fillInAgainText(options.fields, missing())),

    /** The record was deleted on another device (P10.14). */
    gone: gone.asReadonly(),

    /** For "Saved at 18:16", until the next change. */
    savedAt: savedAt.asReadonly(),

    /** Both sides changed these fields; one answer counts for all of them (P18, P10.13). */
    question: computed<ConflictQuestion<Model> | null>(() => asked()),

    /** Changed elsewhere while the owner is changing the same fields here (P10.12). */
    changedElsewhere,

    unchangedEdit: computed(() => base().version !== null && !changed() && !fields().invalid()),
    checkAgain: () => saveRun.checkAgain(),
    save,

    /** Saves the owner's values over the newer version. */
    useMine: () => answer('mine'),

    /** Keeps the other values of the fields in question; other changes are still saved. */
    useOther: () => answer('other'),

    /** Back to the form: nothing is saved and what was typed stays. */
    dismissQuestion,

    /** "Show" in the note of P10.12. */
    showChangedElsewhere(): void {
      const question = changedElsewhere();

      if (question) {
        ask(question);
      }
    },

    /**
     * Hands over what a refresh read. Without changes the new values appear in place (P10.11);
     * with changes the fields stay as they are and `changedElsewhere` says what is new. An answer
     * that comes late, from before a save, changes nothing.
     */
    refresh(current: CurrentRecord<Model>): void {
      if (isOpen() || !isNewerVersion(current.version, base().version)) {
        return;
      }

      if (changed()) {
        const known = newer()?.version ?? null;

        newer.update((record) => (isNewerVersion(known, current.version) ? record : current));
      } else {
        startFrom(current);
      }
    },

    /** Starts again from this record. */
    load,
    discard: () => load(base()),

    /** What the owner typed, for "Copy my text". */
    typedText: () =>
      changedKeys()
        .map((key) => {
          const { label, show = String } = options.fields[key];

          return `${label}: ${unreadableText(fields, key) ?? show(model()[key])}`;
        })
        .join('\n'),

    rememberField(element: HTMLElement): void {
      lastField = element;
    },

    focusLastField: () => lastField?.focus(),
  };

  const surface = inject(OpenSurface, { optional: true });

  // For as long as a save can still be stored, also an upload that takes minutes.
  const stopFollowing = surface?.followSaving(saving);

  const unregister = inject(UnsavedChanges).register({
    sentence: unsavedSentence,
    lastField: () => lastField,
    discard: editForm.discard,
    surface,
  });

  /** Nothing typed is lost: a save without a result, or known not to be saved, goes on elsewhere. */
  function close(): void {
    const form = unsettled();
    const isForgotten = saveRun.isForgotten();
    const open = saveRun.release();

    if (isForgotten) {
      keeping.forgetDraft();
    }

    keeping.close(form, open !== null || reopened());
  }

  inject(DestroyRef).onDestroy(() => {
    unregister();
    stopFollowing?.();
    untracked(close);
  });

  markSecretInputs(fields, options.fields);
  untracked(goOnWithKept);

  return editForm;
}

export type EditForm<Model extends object, Saved = unknown> = ReturnType<
  typeof createEditForm<Model, Saved>
>;
