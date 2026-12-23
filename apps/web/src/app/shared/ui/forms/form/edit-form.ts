import { DestroyRef, computed, effect, inject, signal } from '@angular/core';
import { form } from '@angular/forms/signals';

import { ApiProblem } from '../../../../core/api/problem';
import { ServerClock } from '../../../../core/format/server-clock';
import { OpenSurface, UnsavedChanges } from '../../surface';
import {
  ConflictQuestion,
  CurrentRecord,
  EditFormOptions,
  LoadedRecord,
  SaveOutcome,
} from './edit-form-types';
import { FormDrafts, draftOf, withDraft } from './form-drafts';
import { createRefusals, formMistakes, hasUnreadableText, haveMistakes } from './form-mistakes';
import {
  isNewerVersion,
  isSame,
  isSameRecord,
  joinNouns,
  keysOf,
  pickConflicting,
  trimmedValues,
} from './merge';
import { SaveAttempt, SaveRun } from './save-run';

interface OpenQuestion<Model> extends ConflictQuestion<Model> {
  /** What was in the fields: typing again takes the question back. */
  typed: Model;
  mine: Model;
  base: Model;
  current: CurrentRecord<Model>;
}

const SLOW_AFTER_MS = 10_000;

/**
 * One form from open to saved (P7), on top of Angular's signal forms. Bind `fields.name` with
 * `[formField]` and the form with `<form [appEditForm]>`, which adds the keys and the focus. Call
 * in an injection context.
 *
 * The fields only change when a save succeeded, so a failure never loses what was typed.
 */
export function createEditForm<Model extends object, Saved = unknown>(
  options: EditFormOptions<Model, Saved>,
) {
  const { id, subject = '', whatStays } = options;
  const keys = keysOf(options.fields);
  const drafts = inject(FormDrafts);
  const serverClock = inject(ServerClock);

  const start = withDraft(options.record, drafts.take<Model>(id));
  const base = signal<LoadedRecord<Model>>(start.base);
  const model = signal<Model>(start.values);

  const asked = signal<OpenQuestion<Model> | null>(null);
  const newer = signal<CurrentRecord<Model> | null>(start.newer);
  const attempts = signal(0);
  const saving = signal(false);
  const slow = signal(false);
  const problem = signal<ApiProblem | null>(null);
  const gone = signal(false);
  const savedAt = signal<string | null>(null);

  const refusals = createRefusals(options.fields, model);
  const saveRun = new SaveRun(options);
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

  const changed = computed(() => changedKeys().length > 0);

  const changedNouns = computed(() => changedKeys().map((key) => options.fields[key].noun));

  /** "You changed the name and the weight of Black E." */
  const unsavedSentence = computed(() => {
    if (!changed()) {
      return null;
    }

    const about = subject ? ` of ${subject}` : '';
    const sentence = `You changed ${joinNouns(changedNouns())}${about}.`;

    return whatStays ? `${sentence} ${whatStays}` : sentence;
  });

  const changedElsewhere = computed<ConflictQuestion<Model> | null>(() => {
    const current = newer();

    if (!current) {
      return null;
    }

    const { conflicts } = saveRun.merge(base().values, trimmed(), current.values);

    return conflicts.length > 0 ? { conflicts, changedAt: current.changedAt } : null;
  });

  function load(record: LoadedRecord<Model>): void {
    base.set({ values: record.values, version: record.version });
    model.set(record.values);
    fields().reset();
    refusals.clear();
    problem.set(null);
    newer.set(null);
    asked.set(null);
    saveRun.startOver();
  }

  function ask(
    question: ConflictQuestion<Model>,
    current: CurrentRecord<Model>,
    mine: Model,
    startedFrom: Model,
  ): void {
    asked.set({ ...question, current, mine, base: startedFrom, typed: model() });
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

  function fail(failure: ApiProblem): SaveOutcome {
    if (failure.status === 404 && base().version !== null) {
      gone.set(true);
      asked.set(null);
      newer.set(null);
      return 'gone';
    }

    if (refusals.take(failure, options.explain?.(failure) ?? null)) {
      return showMistakes();
    }

    problem.set(failure);
    return 'failed';
  }

  async function run(attempt: SaveAttempt<Model>, onSaved = options.onSaved): Promise<SaveOutcome> {
    saving.set(true);
    problem.set(null);

    const result = await saveRun.run(attempt);

    saving.set(false);

    if (result.kind === 'failed') {
      return fail(result.problem);
    }

    if (result.kind === 'asking') {
      const { question, current } = result;

      ask(question, current, result.attempt.values, result.attempt.base);
      return 'asking';
    }

    load(options.readSaved?.(result.saved) ?? result.attempt);
    savedAt.set(new Date(Date.now() + serverClock.offsetMs()).toISOString());
    onSaved?.(result.saved);

    return 'saved';
  }

  async function save(): Promise<SaveOutcome> {
    if (saving()) {
      return 'busy';
    }

    // The server gets to judge again: a name that was taken may be free by now.
    refusals.clear();
    problem.set(null);

    if (fields().invalid()) {
      return showMistakes();
    }

    const { values, version } = base();

    return run({ values: trimmed(), base: values, version, notUsed: null });
  }

  async function answer(choice: 'mine' | 'other'): Promise<SaveOutcome> {
    const question = asked();

    if (!question || saving()) {
      return 'busy';
    }

    const { conflicts, mine } = question;
    const { values, version } = question.current;
    const { merged } = saveRun.merge(question.base, mine, values);

    refusals.clear();
    problem.set(null);

    if (choice === 'mine') {
      if (fields().invalid()) {
        return showMistakes();
      }

      const notUsed = pickConflicting(values, conflicts);

      return run({ values: merged, base: values, version, notUsed });
    }

    const kept = { ...merged, ...pickConflicting(values, conflicts) };
    const notUsed = pickConflicting(mine, conflicts);

    // A mistake in a value that the other one replaces doesn't matter any more.
    const ownKeys = keys.filter(
      (key) =>
        !(key in notUsed) &&
        (isSame(options.fields, key, kept, mine) || hasUnreadableText(fields, key)),
    );

    if (haveMistakes(fields, ownKeys)) {
      return showMistakes();
    }

    let outcome: SaveOutcome = 'saved';

    if (isSameRecord(options.fields, kept, values)) {
      load({ values, version });
    } else {
      // Not `onSaved`: the page says "Kept the value from the other device" instead.
      outcome = await run({ values: kept, base: values, version, notUsed }, () => undefined);
    }

    if (outcome !== 'saved') {
      return outcome;
    }

    options.onKeptOther?.();
    return 'kept_other';
  }

  effect(() => {
    if (drafts.needsSignIn() && changed()) {
      drafts.keep(id, draftOf(options.fields, model(), base()));
    } else {
      drafts.forget(id);
    }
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

    saving: saving.asReadonly(),

    /** "This is taking longer than usual." */
    slow: slow.asReadonly(),
    problem: problem.asReadonly(),

    /** The record was deleted on another device (P10.14). */
    gone: gone.asReadonly(),

    /** For "Saved at 18:16", until the next change. */
    savedAt: savedAt.asReadonly(),

    /** Both sides changed these fields; one answer counts for all of them (P18, P10.13). */
    question: computed<ConflictQuestion<Model> | null>(() => asked()),

    /** Changed elsewhere while the owner is changing the same fields here (P10.12). */
    changedElsewhere,

    save,

    /** Saves the owner's values over the newer version. */
    useMine: () => answer('mine'),

    /** Keeps the other values of the fields in question; other changes are still saved. */
    useOther: () => answer('other'),

    /** Back to the form: nothing is saved and what was typed stays. */
    dismissQuestion,

    /** "Show" in the note of P10.12. */
    showChangedElsewhere(): void {
      const current = newer();
      const question = changedElsewhere();

      if (current && question) {
        ask(question, current, trimmed(), base().values);
      }
    },

    /**
     * Hands over what a refresh read. Without changes the new values appear in place (P10.11);
     * with changes the fields stay as they are and `changedElsewhere` says what is new. An answer
     * that comes late, from before a save, changes nothing.
     */
    refresh(current: CurrentRecord<Model>): void {
      if (saving() || !isNewerVersion(current.version, base().version)) {
        return;
      }

      if (changed()) {
        const known = newer()?.version ?? null;

        newer.update((record) => (isNewerVersion(known, current.version) ? record : current));
      } else {
        load(current);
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

          return `${label}: ${show(model()[key])}`;
        })
        .join('\n'),

    rememberField(element: HTMLElement): void {
      lastField = element;
    },

    focusLastField: () => lastField?.focus(),
  };

  const unregister = inject(UnsavedChanges).register({
    sentence: unsavedSentence,
    lastField: () => lastField,
    discard: editForm.discard,
    surface: inject(OpenSurface, { optional: true }),
  });

  inject(DestroyRef).onDestroy(unregister);

  return editForm;
}

export type EditForm<Model extends object, Saved = unknown> = ReturnType<
  typeof createEditForm<Model, Saved>
>;
