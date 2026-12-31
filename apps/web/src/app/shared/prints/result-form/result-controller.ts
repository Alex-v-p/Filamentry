/**
 * One open form: its answers, what they show, and saving them with one key (D6, "Saving"). Call in
 * an injection context.
 */
import {
  ApplicationRef,
  DestroyRef,
  Signal,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { map, of, switchMap, tap } from 'rxjs';

import { randomId } from '../../../core/api/random-id';
import { ApiClient } from '../../../core/api/api-client';
import { SessionStore } from '../../../core/auth/session-store';
import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';
import { OpenSurface, PhoneForm } from '../../ui/surface';
import { createEditForm } from '../../ui/forms';
import { Answers, type Choice, FoundWeighings, NO_ANSWERS } from './answers';
import type { AttemptView, ResultEffect, ResultFormFacts } from './api-types';
import { carriedOver } from './carried-over';
import { createEffectPreview } from './effect-preview';
import { FormContext, FormState, formState } from './form-state';
import { goodsForResult } from './parts-rules';
import { createPhotoUpload } from './photo-upload';
import { confirmRequest, draftRequest, logRequest } from './request';
import { SavedMessages } from './saved-messages';
import type { ResultFormInput, ResultFormOutcome } from './result-form-types';
import { Problems, hasProblems, problemsOf } from './validation';
import {
  askAboutWeighings,
  questionInRefusal,
  spoolsToAskAbout,
  weighingsKey,
} from './weighing-questions';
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
  const clock = inject(Clock);
  const serverClock = inject(ServerClock);
  const injector = inject(ApplicationRef).injector;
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
  const draftId =
    input.use === 'log'
      ? (input.about?.plannedRunId ??
        input.about?.plateId ??
        input.about?.revisionId ??
        input.about?.modelId)
      : null;
  const name = printName(attempt);
  const title = formTitle(input.use, context().facts.said, attempt);

  /** Presses of the main button. Mistakes show after the first one. */
  const attempts = signal(0);

  /** The main button was pressed, and the save itself isn't under way yet. */
  const isPreparing = signal(false);

  /** The request that was warned about: any other one gets its own warning. */
  const overShownFor = signal<{ key: string; tokens: string[] } | null>(null);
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
  // The same unallocated row must have the same ID in previews, retries and the save.
  const unallocated = new Map<string, string>();
  function stateFor(values: Answers): FormState {
    const current = formState(context(), values);
    for (const { state: line } of current.lines) {
      if (!line.spool && !line.lineId) {
        line.lineId = unallocated.get(line.key) ?? randomId();
        unallocated.set(line.key, line.lineId);
      }
    }
    return current;
  }
  const state: Signal<FormState> = computed(() => stateFor(answers()));

  function outcomeOf(view: AttemptView): ResultFormOutcome {
    if (view.waiting_because === 'same_print') {
      return {
        kind: 'not-counted',
        printId: view.id,
        ...(view.undo_id && { undo: { kind: 'printer' as const, id: view.undo_id } }),
      };
    }

    const stillOpen =
      !view.settlement_complete || view.owner_result === 'unknown' || view.state === 'running';

    const changed = (view as AttemptView & { plan_changed_at_start?: boolean })
      .plan_changed_at_start;
    return {
      kind: 'saved',
      printId: view.id,
      stillOpen,
      undoEventId: view.undo_id ?? '',
      ...(changed ? { notice: 'The plan changed. Started with the spool shown.' } : {}),
    };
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
    id: `print-result-${input.use}-${printId ?? draftId ?? 'new'}`,
    record: { values: { answers: startingAnswers(input) }, version: null },
    fields: { answers: { label: 'Your answers', noun: nounOf(input.use, name) } },
    whatStays: input.use === 'confirm' ? 'The print stays in “Prints to confirm”.' : undefined,
    neverCombines: true,
    send: ({ values, idempotencyKey, override_tokens }) => {
      const now = stateFor(values.answers);

      if (input.use === 'log') {
        const body = logRequest(context(), now, values.answers);
        const run = body.planned_run_id;
        const action = body.status === 'started' ? 'started' : body.result;
        if (
          run &&
          (action === 'started' || action === 'good' || action === 'failed' || action === 'unknown')
        ) {
          return api.post('/api/v1/planner/runs/{run_id}/record', {
            path: { run_id: run },
            body: {
              action,
              planned_run_id: run,
              plate_id: body.plate_id,
              model_id: body.model_id,
              name: body.name,
              notes: body.notes,
              photo: body.photo,
              started_at: body.started_at,
              ended_at: body.ended_at,
              basis: body.basis,
              lines: body.lines,
              contents: body.contents,
              override_tokens,
            },
            idempotencyKey,
          });
        }
        return api.post('/api/v1/printer/attempts', {
          body: { ...body, ...(override_tokens && { override_tokens }) },
          idempotencyKey,
        });
      }

      const body = confirmRequest(context(), now, values.answers);
      const run = attempt?.planned_run_id;
      const action = body.result;
      if (
        input.use === 'confirm' &&
        run &&
        (action === 'good' || action === 'failed' || action === 'unknown')
      ) {
        return api.post('/api/v1/planner/runs/{run_id}/record', {
          path: { run_id: run },
          body: {
            action,
            attempt_id: printId,
            version: body.version,
            basis: body.basis,
            patch: true,
            corrects: body.corrects,
            notes: body.notes,
            photo: body.photo,
            ...body.times,
            lines: body.lines,
            contents: body.contents,
            override_tokens,
          },
          idempotencyKey,
        });
      }
      return api.post('/api/v1/printer/attempts/{attempt_id}/confirm', {
        path: { attempt_id: printId! },
        body: { ...body, ...(override_tokens && { override_tokens }) },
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

  /** Under way, or without an answer. */
  const isSent = computed(() => form.saving() || form.noAnswer());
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
  const shortcutRequest = signal<string | null>(null);
  function restoreShortcut(choice: Choice): void {
    chooseResult(choice);
    shortcutRequest.set(requestKey());
  }
  const carried = computed(() => {
    const warned = input.warned;
    return (
      warned &&
      context().facts.basis === warned.basis &&
      shortcutRequest() === requestKey() &&
      JSON.stringify(warned.spools) === JSON.stringify(preview.effect()?.spools)
    );
  });
  const isOverShown = computed(() => overShownFor()?.key === requestKey() || !!carried());

  const preview = createEffectPreview({
    body: computed(() => {
      const isChanged = input.use !== 'change' || form.changed();

      // Not emptied while saving: the fields are locked, so the last answer stays true.
      return isChanged && areFactsCurrent() && !state().leftOver.length ? request() : null;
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

  /** Only spools and times that the facts of the form don't cover are asked about. */
  const weighings = createEffectPreview<FoundWeighings['questions']>({
    body: computed(() => {
      const spools = spoolsToAskAbout(context(), answers());

      return spools.length > 0 && !state().shown.spoolOnly
        ? { about: weighingsKey(context(), answers()), spools }
        : null;
    }),
    send: () => {
      const about = weighingsKey(context(), answers());
      const spools = spoolsToAskAbout(context(), answers());

      return askAboutWeighings(api, context(), answers(), spools).pipe(
        tap((questions) => rememberWeighings({ about, questions })),
      );
    },
  });

  function rememberWeighings(found: FoundWeighings): void {
    const isNew = JSON.stringify(found) !== JSON.stringify(answers().weighings);

    // What was sent stays as it is until its result is known.
    if (isNew && !isSent() && found.about === weighingsKey(context(), answers())) {
      setAnswers({ ...answers(), weighings: found });
    }
  }

  // The save has the last word: what it refuses is asked, also when asking before didn't work.
  effect(() => {
    const problem = form.problem();

    if (!problem || isSent()) {
      return;
    }

    untracked(() => {
      const refused = questionInRefusal(problem, context());
      const about = weighingsKey(context(), answers());
      const known = answers().weighings;

      if (refused) {
        const others = known?.about === about ? known.questions : {};

        rememberWeighings({
          about,
          questions: { ...others, [refused.spoolId]: refused.question },
        });
      }
    });
  });

  // Kept as soon as the lines change, so that it doesn't move again with the next key.
  effect(() => {
    const { facts, draft } = context();
    const current = answers();
    const isOfEarlierDraft =
      input.use === 'log' && JSON.stringify(draft) !== JSON.stringify(draftRequest(input, current));

    if (isSent() || isOfEarlierDraft) {
      return;
    }

    const carried = carriedOver(current, facts.lines);

    if (carried !== current) {
      untracked(() => setAnswers(carried));
    }
  });

  // Sample prints can use the furthest point of the recording, which the form does not have.
  const latestEnd = computed(() =>
    context().facts.is_demo ? null : clock.now() + serverClock.offsetMs(),
  );
  const latestStart = computed(() => {
    const end = latestEnd();

    // The server allows five minutes of clock skew when logging a print still in progress.
    return end !== null && input.use === 'log' && state().result === 'running'
      ? end + 5 * 60_000
      : end;
  });
  const allProblems = computed(() =>
    problemsOf(context(), state(), answers(), latestStart(), latestEnd()),
  );
  const problems = computed<Problems | null>(() => (attempts() > 0 ? allProblems() : null));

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

  function chooseResult(result: Choice): void {
    if (result === 'running') {
      // More can hide the answers temporarily. Keep them until a start is actually saved.
      answer((current) => ({ ...current, result }));
      return;
    }
    const parts = state().parts;
    const goods = goodsForResult(
      result,
      parts.map((part) => ({ id: part.line.revision_id, copies: part.line.copies })),
      result === 'partly_good' &&
        state().result !== 'partly_good' &&
        !Object.keys(answers().parts).length
        ? {}
        : Object.fromEntries(parts.map((part) => [part.line.revision_id, part.good])),
    );

    answer((current) => ({
      ...current,
      result,
      parts: Object.fromEntries(
        Object.entries(goods).map(([id, good]) => [
          id,
          current.parts[id]?.typed !== undefined
            ? current.parts[id]
            : { ...current.parts[id], good, typed: undefined },
        ]),
      ),
    }));
  }

  function setAnswers(changed: Answers): void {
    form.fields.answers().value.set(changed);
  }

  /** "They're two prints": that question is gone, also until the print is read again. */
  function keepApart(otherId: string): void {
    const { facts } = given();

    if (facts.same_print?.other_attempt_id === otherId) {
      keptApartIn.set(facts);
    }
  }

  function hasMistakes(): boolean {
    return hasProblems(allProblems());
  }

  async function save(tokens: string[] = []): Promise<'saved' | 'mistakes' | 'stopped'> {
    if (form.saving() || form.noAnswer()) {
      await form.save();
      return 'stopped';
    }

    // A second press while the first one still waits does nothing.
    if (isPreparing()) {
      return 'stopped';
    }

    isPreparing.set(true);

    try {
      // A question about a weighing decides what the fields ask, so it comes before the mistakes.
      await weighings.now();

      if (isClosed) {
        return 'stopped';
      }

      attempts.update((count) => count + 1);

      if (hasMistakes()) {
        return 'mistakes';
      }

      // Also waits for the lines of the plate that was just chosen.
      return areFactsCurrent() ? await saveChecked(tokens) : 'stopped';
    } finally {
      isPreparing.set(false);
    }
  }

  /** The fields are locked, but the form can close and other facts can come in while it waits. */
  async function saveChecked(tokens: string[]): Promise<'saved' | 'mistakes' | 'stopped'> {
    const checked = typedKey();

    // A running upload is waited for; when it fails nothing is saved.
    const hasPhoto = !state().shown.photo || (await photo.finished());

    if (isClosed) {
      return 'stopped';
    }

    if (!hasPhoto || (state().shown.photo && photo.problem())) {
      return 'mistakes';
    }

    await weighings.now();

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
      return saveChecked(tokens);
    }

    lastEffect = effect;

    // More than a spool should hold: the first press only warns.
    if (effect?.spools.some((spool) => spool.over_by_g !== null) && !isOverShown()) {
      overShownFor.set({ key: asked, tokens: effect.overdraw_tokens ?? [] });
      return 'stopped';
    }

    const shown = overShownFor();
    const consent =
      shown?.key === asked
        ? [...tokens, ...shown.tokens]
        : carried()
          ? [...tokens, ...(effect?.overdraw_tokens ?? [])]
          : tokens;
    return (await form.save(consent)) === 'saved' ? 'saved' : 'stopped';
  }

  /** Without the photo and the questions, which arrive by themselves. */
  function typedKey(): string {
    return JSON.stringify({ ...answers(), photo: undefined, weighings: undefined });
  }

  inject(DestroyRef).onDestroy(() => {
    isClosed = true;
    stopFollowing?.();
  });

  return {
    context,
    latestStart,
    latestEnd,
    input,
    name,
    title,
    form,
    answers,
    state,
    problems,
    allProblems,
    preview,
    unsaved,
    attempts: attempts.asReadonly(),
    isBusy,
    isLocked,
    isOverShown,
    photo,
    answer,
    chooseResult,
    restoreShortcut,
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

  const { name = '', modelId, plateId, revisionId } = input.about;

  return { ...NO_ANSWERS, printed: { name, detail: '', modelId, plateId, revisionId } };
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
