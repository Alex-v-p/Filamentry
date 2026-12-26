/**
 * One open form: its answers, what they show, and saving them with one key (D6, "Saving"). Call in
 * an injection context.
 */
import { DestroyRef, Injector, Signal, computed, inject, signal } from '@angular/core';
import { map, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';
import { PhoneForm } from '../../ui/surface';
import { createEditForm } from '../../ui/forms';
import { Answers, NO_ANSWERS } from './answers';
import type { AttemptView, ResultEffect } from './api-types';
import { createEffectPreview } from './effect-preview';
import { FormContext, FormState, formState } from './form-state';
import { confirmRequest, logRequest } from './request';
import { SavedMessages } from './saved-messages';
import type { ResultFormInput, ResultFormOutcome } from './result-form-types';
import { Problems, hasProblems, problemsOf } from './validation';
import { formTitle, printName } from './words';

export interface ControllerOptions {
  context: Signal<FormContext>;

  saved: (outcome: ResultFormOutcome) => void;
}

export function createResultController({ context, saved }: ControllerOptions) {
  const api = inject(ApiClient);
  const injector = inject(Injector);
  const messages = inject(SavedMessages);
  const isPhone = inject(PhoneForm).isPhone;

  const { input, attempt } = context();
  const printId = attempt?.id ?? null;
  const name = printName(attempt);
  const title = formTitle(input.use, context().facts.said, attempt);

  /** Mistakes show after the first press of the main button. */
  const isChecked = signal(false);
  const isOverShown = signal(false);
  const upload = signal<Promise<boolean> | null>(null);
  let lastEffect: ResultEffect | null = null;
  let isPreparing = false;
  let isStored = false;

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

  const preview = createEffectPreview({
    body: computed(() => {
      const now = state();
      const isReady = now.result !== null && (input.use !== 'change' || form.changed());

      // Not emptied while saving: the fields are locked, so the last answer stays true.
      if (!isReady) {
        return null;
      }

      return input.use === 'log'
        ? logRequest(context(), now, answers())
        : confirmRequest(context(), now, answers());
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
    isChecked() ? problemsOf(context(), state(), answers()) : null,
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
    if (form.saving() || form.noAnswer()) {
      return;
    }

    isOverShown.set(false);
    form.fields.answers().value.set(change(answers()));
  }

  async function save(): Promise<'saved' | 'mistakes' | 'stopped'> {
    if (form.saving() || form.noAnswer()) {
      await form.save();
      return 'stopped';
    }

    isChecked.set(true);

    if (hasProblems(problemsOf(context(), state(), answers()))) {
      return 'mistakes';
    }

    // A second press while the first one still waits does nothing.
    if (isPreparing) {
      return 'stopped';
    }

    isPreparing = true;

    try {
      return await saveChecked();
    } finally {
      isPreparing = false;
    }
  }

  async function saveChecked(): Promise<'saved' | 'mistakes' | 'stopped'> {
    // A running upload is waited for; when it fails nothing is saved.
    if (upload() && !(await upload())) {
      return 'mistakes';
    }

    lastEffect = await preview.now();

    const isOver = lastEffect?.spools.some((spool) => spool.over_by_g !== null);

    // More than a spool should hold: the first press only warns.
    if (isOver && !isOverShown()) {
      isOverShown.set(true);
      return 'stopped';
    }

    return (await form.save()) === 'saved' ? 'saved' : 'stopped';
  }

  /** The upload that is under way, if any. */
  function follow(running: Promise<boolean> | null): void {
    upload.set(running);
    void running?.finally(() => upload.set(null));
  }

  inject(DestroyRef).onDestroy(() => {
    const photo = answers().photo;
    const isKept = form.noAnswer() || form.problem() !== null;

    // Closed without saving: the loose photo is deleted. The server forgets it after a day anyway.
    if (photo?.kind === 'upload' && !isStored && !isKept) {
      discardPhoto(api, photo.uploadId);
    }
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
    isOverShown: isOverShown.asReadonly(),
    follow,
    answer,
    save,
  };
}

export type ResultController = ReturnType<typeof createResultController>;

/** A failure is silent: a loose photo harms nothing. */
export function discardPhoto(api: ApiClient, uploadId: string): void {
  api
    .delete('/api/v1/printer/uploads/print-photos/{photo_id}', {
      path: { photo_id: uploadId },
      idempotencyKey: randomId(),
    })
    .subscribe({ error: () => undefined });
}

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
