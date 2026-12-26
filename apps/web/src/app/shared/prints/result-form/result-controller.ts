/**
 * One open form: its answers, what they show, and saving them with one key (D6, "Saving"). Call in
 * an injection context.
 */
import { DestroyRef, Injector, Signal, computed, inject, signal } from '@angular/core';
import { map, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { SessionStore } from '../../../core/auth/session-store';
import { OpenSurface, PhoneForm } from '../../ui/surface';
import { createEditForm } from '../../ui/forms';
import { Answers, NO_ANSWERS } from './answers';
import type { AttemptView, ResultEffect, ResultFormFacts } from './api-types';
import { createEffectPreview } from './effect-preview';
import { FormContext, FormState, formState } from './form-state';
import { createPhotoUpload } from './photo-upload';
import { confirmRequest, logRequest } from './request';
import { SavedMessages } from './saved-messages';
import type { ResultFormInput, ResultFormOutcome } from './result-form-types';
import { Problems, hasProblems, problemsOf } from './validation';
import { formTitle, printName } from './words';

export interface ControllerOptions {
  context: Signal<FormContext>;

  /** False while the lines and parts are of an earlier plate or time in the log. */
  areFactsCurrent: Signal<boolean>;

  saved: (outcome: ResultFormOutcome) => void;
}

export function createResultController({
  context: given,
  areFactsCurrent,
  saved,
}: ControllerOptions) {
  const api = inject(ApiClient);
  const injector = inject(Injector);
  const messages = inject(SavedMessages);
  const session = inject(SessionStore);
  const surface = inject(OpenSurface, { optional: true });
  const isPhone = inject(PhoneForm).isPhone;

  /** The facts whose question "the same print?" was answered. New facts can ask about another. */
  const keptApartIn = signal<ResultFormFacts | null>(null);

  const context = computed<FormContext>(() => {
    const now = given();

    return now.facts === keptApartIn()
      ? { ...now, facts: { ...now.facts, same_print: null } }
      : now;
  });

  const { input, attempt } = context();
  const printId = attempt?.id ?? null;
  const name = printName(attempt);
  const title = formTitle(input.use, context().facts.said, attempt);

  /** Presses of the main button. Mistakes show after the first one. */
  const attempts = signal(0);

  /** The main button was pressed, and the save itself isn't under way yet. */
  const isPreparing = signal(false);

  /** The request that was warned about: any other one gets its own warning. */
  const overShownFor = signal<string | null>(null);
  let lastEffect: ResultEffect | null = null;
  let isStored = false;
  let isClosed = false;

  // Made before the form, which lets go of its save when it closes.
  const photo = createPhotoUpload({
    photo: computed(() => answers().photo),
    put: (chosen) => setAnswers({ ...answers(), photo: chosen }),
    canTake: () => !form.saving() && !form.noAnswer(),
    isStillNeeded: () =>
      isStored ||
      form.saving() ||
      form.noAnswer() ||
      form.problem() !== null ||
      // What was typed is kept until the owner signed in again.
      session.state() === 'signed_out',
  });

  const answers = computed(() => form.values().answers);
  const state: Signal<FormState> = computed(() => formState(context(), answers()));

  function outcomeOf(view: AttemptView): ResultFormOutcome {
    if (view.waiting_because === 'same_print') {
      return { kind: 'not-counted', printId: view.id };
    }

    const stillOpen =
      !view.settlement_complete || view.owner_result === 'unknown' || view.state === 'running';

    return { kind: 'saved', printId: view.id, stillOpen, undoEventId: view.undo_id ?? '' };
  }

  function announce(view: AttemptView): void {
    isStored = true;
    messages.saved({
      use: input.use,
      name: printName(view, answers().printed?.name),
      view,
      effect: lastEffect,
      isPhone: isPhone(),
    });
  }

  const readPrint = (id: string) =>
    api.get('/api/v1/printer/attempts/{attempt_id}', { path: { attempt_id: id } });

  const form = createEditForm<{ answers: Answers }, AttemptView>({
    id: `print-result-${input.use}-${printId ?? 'new'}`,
    record: { values: { answers: startingAnswers(input) }, version: null },
    fields: { answers: { label: 'Your answers', noun: nounOf(input.use, name) } },
    whatStays: input.use === 'confirm' ? 'The print stays in “Prints to confirm”.' : undefined,
    neverCombines: true,
    send: ({ values, idempotencyKey }) => {
      const now = formState(context(), values.answers);

      if (input.use === 'log') {
        return api.post('/api/v1/printer/attempts', {
          body: logRequest(context(), now, values.answers),
          idempotencyKey,
        });
      }

      return api.post('/api/v1/printer/attempts/{attempt_id}/confirm', {
        path: { attempt_id: printId! },
        body: confirmRequest(context(), now, values.answers),
        idempotencyKey,
      });
    },
    // The stored answer only names the print and what undoes the save.
    readStored: (result) => {
      const stored = result as unknown as { id: string; undo_id: string | null };

      return of(stored).pipe(
        switchMap(({ id, undo_id }) => readPrint(id).pipe(map((view) => ({ ...view, undo_id })))),
      );
    },
    whenClosed: {
      name: () => nounOf(input.use, name),
      about: title,
      title: () => name,
      address: addressOf(input.use, printId),
      // Loaded late, because the service opens this form.
      reopen: () =>
        void import('./print-result-forms').then((module) =>
          injector.get(module.PrintResultForms).open(input, document.body),
        ),
      saved: announce,
    },
    onSaved: (view) => {
      announce(view);
      saved(outcomeOf(view));
    },
  });

  const isBusy = computed(() => isPreparing() || form.saving());
  const isLocked = computed(() => isBusy() || form.noAnswer());
  const stopFollowing = surface?.followSaving(isPreparing);

  /** What would be sent now. */
  const request = computed(() =>
    input.use === 'log'
      ? logRequest(context(), state(), answers())
      : confirmRequest(context(), state(), answers()),
  );
  const requestKey = computed(() => JSON.stringify(request()));
  const isOverShown = computed(() => overShownFor() === requestKey());

  const preview = createEffectPreview({
    body: computed(() => {
      const isChanged = input.use !== 'change' || form.changed();

      // Not emptied while saving: the fields are locked, so the last answer stays true.
      return state().result !== null && isChanged && areFactsCurrent() ? request() : null;
    }),
    send: () =>
      input.use === 'log'
        ? api.post('/api/v1/printer/attempts/preview', {
            body: logRequest(context(), state(), answers()),
          })
        : api.post('/api/v1/printer/attempts/{attempt_id}/confirm/preview', {
            path: { attempt_id: printId! },
            body: confirmRequest(context(), state(), answers()),
          }),
  });

  const problems = computed<Problems | null>(() =>
    attempts() > 0 ? problemsOf(context(), state(), answers()) : null,
  );

  /** What would be lost on closing; the frame of a drawer asks with it. */
  const unsaved = computed(() => {
    if (!form.changed() || form.noAnswer()) {
      return null;
    }

    switch (input.use) {
      case 'confirm':
        return `Your result for ${name} isn’t saved. The print stays in “Prints to confirm”.`;
      case 'change':
        return `Your changes to ${name} aren’t saved.`;
      default: {
        const typed = answers().printed?.name;

        return typed ? `The print of ${typed} isn’t saved yet.` : 'This print isn’t saved yet.';
      }
    }
  });

  function answer(change: (current: Answers) => Answers): void {
    if (!isLocked()) {
      setAnswers(change(answers()));
    }
  }

  function setAnswers(changed: Answers): void {
    form.fields.answers().value.set(changed);
  }

  /** "They're two prints": that question is gone, also until the print is read again. */
  function keepApart(): void {
    keptApartIn.set(given().facts);
  }

  function hasMistakes(): boolean {
    return hasProblems(problemsOf(context(), state(), answers()));
  }

  async function save(): Promise<'saved' | 'mistakes' | 'stopped'> {
    if (form.saving() || form.noAnswer()) {
      await form.save();
      return 'stopped';
    }

    // A second press while the first one still waits does nothing.
    if (isPreparing()) {
      return 'stopped';
    }

    attempts.update((count) => count + 1);

    if (hasMistakes()) {
      return 'mistakes';
    }

    // Also waits for the lines of the plate that was just chosen.
    if (!areFactsCurrent()) {
      return 'stopped';
    }

    isPreparing.set(true);

    try {
      return await saveChecked();
    } finally {
      isPreparing.set(false);
    }
  }

  /** The fields are locked, but the form can close and other facts can come in while it waits. */
  async function saveChecked(): Promise<'saved' | 'mistakes' | 'stopped'> {
    const checked = typedKey();

    // A running upload is waited for; when it fails nothing is saved.
    const hasPhoto = !state().shown.photo || (await photo.finished());

    if (isClosed) {
      return 'stopped';
    }

    if (!hasPhoto) {
      return 'mistakes';
    }

    const asked = requestKey();
    const effect = await preview.now();

    // Discarded meanwhile.
    if (isClosed || typedKey() !== checked) {
      return 'stopped';
    }

    if (hasMistakes()) {
      return 'mistakes';
    }

    if (requestKey() !== asked) {
      return saveChecked();
    }

    lastEffect = effect;

    // More than a spool should hold: the first press only warns.
    if (effect?.spools.some((spool) => spool.over_by_g !== null) && !isOverShown()) {
      overShownFor.set(asked);
      return 'stopped';
    }

    return (await form.save()) === 'saved' ? 'saved' : 'stopped';
  }

  /** Without the photo, which arrives by itself. */
  function typedKey(): string {
    return JSON.stringify({ ...answers(), photo: undefined });
  }

  inject(DestroyRef).onDestroy(() => {
    isClosed = true;
    stopFollowing?.();
  });

  return {
    context,
    input,
    name,
    title,
    form,
    answers,
    state,
    problems,
    preview,
    unsaved,
    attempts: attempts.asReadonly(),
    isBusy,
    isLocked,
    isOverShown,
    photo,
    answer,
    keepApart,
    save,
  };
}

export type ResultController = ReturnType<typeof createResultController>;

/** What the form was opened about is filled in, which is no change of the owner. */
export function startingAnswers(input: ResultFormInput): Answers {
  if (input.use !== 'log' || !input.about) {
    return NO_ANSWERS;
  }

  const { name = '', plateId, revisionId } = input.about;

  return { ...NO_ANSWERS, printed: { name, detail: '', plateId, revisionId } };
}

function nounOf(use: 'confirm' | 'change' | 'log', name: string): string {
  switch (use) {
    case 'confirm':
      return `your result for ${name}`;
    case 'change':
      return `your changes to ${name}`;
    default:
      return 'the print';
  }
}

function addressOf(use: 'confirm' | 'change' | 'log', printId: string | null): string {
  if (use === 'log') {
    return '/printer/log';
  }

  return use === 'change' ? `/printer/prints/${printId}/change` : `/printer/confirm/${printId}`;
}
