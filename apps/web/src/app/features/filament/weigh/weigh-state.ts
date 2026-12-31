/**
 * What the weigh panel knows and draws: the values as they would be sent, the question, the
 * mistakes and the buttons. The panel itself does what the owner presses.
 */
import { computed, signal } from '@angular/core';

import { EMPTY_SPOOL_WEIGHT, SCALE_WEIGHT, readGrams } from './grams-entry';
import { createAnswers } from './weigh-answers';
import type { WeighForm } from './weigh-form';
import type { LivePreview } from './weigh-preview';
import { createQuestion } from './weigh-question';
import { SpoolFacts, savedTareOf } from './weigh-spool';
import type { PanelButton } from './weigh-view';

export interface WeighStateSources {
  /** Opened from the result form of this print. */
  printId: () => string | null;

  words: () => { save: string; cancel: string } | null;
}

export function createWeighState({ printId, words }: WeighStateSources) {
  // These follow once the inputs of the panel are known.
  const form = signal<WeighForm | null>(null);
  const live = signal<LivePreview | null>(null);
  const spoolFacts = signal<SpoolFacts | null>(null);

  /** The weight field was left, or saving was tried: mistakes show from then on. */
  const isChecked = signal(false);

  /** From a stored weighing until the next spool is there, or the drawer is gone. */
  const isStored = signal(false);

  /** The spool, the fields and the answers wait: what was sent may not change under it. */
  const locked = computed(() => {
    const current = form();

    return isStored() || (!!current && (current.saving() || current.noAnswer()));
  });

  const values = computed(() => form()?.values() ?? null);

  const info = computed(() => spoolFacts()?.data() ?? null);

  const savedTare = computed(() => savedTareOf(info()?.spool));

  /**
   * With a saved empty weight there is no field for one, so none is sent. Until the spool is read
   * that isn't known, and what was typed in an earlier visit stays.
   */
  const entered = computed(() => {
    const typed = values();

    return typed && { ...typed, tare: savedTare() === null ? typed.tare : '' };
  });

  const offers = computed(() => {
    const isDemo = info()?.spool.simulated;

    if (!printId() || isDemo === undefined) {
      return 'both';
    }

    return isDemo ? 'demo' : 'own';
  });

  const preview = computed(() => live()?.preview() ?? null);

  const question = createQuestion({
    values: entered,
    preview,
    isLoading: computed(() => live()?.isLoading() ?? false),
    printId,
    words,
    slot: () => info()?.page.slot?.channel ?? null,
  });

  const tareProblem = computed(() => readGrams(values()?.tare ?? '', EMPTY_SPOOL_WEIGHT).problem);

  const weightProblem = computed(() => {
    const isShown = isChecked() || (form()?.attempts() ?? 0) > 0;

    return isShown ? readGrams(values()?.weight ?? '', SCALE_WEIGHT).problem : null;
  });

  const buttons = computed<PanelButton[]>(() => {
    const all = question.view().buttons;

    if (!form()?.noAnswer()) {
      return all;
    }

    const save = all.filter((button) => button.action === 'save').slice(0, 1);

    return [...save, { action: 'cancel', label: 'Close' }];
  });

  const problemNote = {
    problem: computed(() => {
      const problem = form()?.problem() ?? null;

      // That question itself is on screen.
      return problem?.code === 'question_changed' ? null : problem;
    }),
    noAnswer: computed(() => form()?.noAnswer() ?? false),
  };

  return {
    form,
    live,
    spoolFacts,
    isChecked,
    isStored,
    locked,
    values,
    info,
    savedTare,
    entered,
    offers,
    preview,
    question,
    answers: createAnswers(question, form),
    view: question.view,
    tareProblem,
    weightProblem,
    buttons,
    problemNote,
  };
}
