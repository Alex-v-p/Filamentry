/**
 * The question of the panel and what it draws: which prints the owner was shown, and the answers
 * that go with a save. Every amount and question comes from the server.
 */
import { Signal, computed, signal, untracked } from '@angular/core';

import type { Seen, WeighValues } from './weigh-form';
import { NOTHING_SHOWN, withPreview } from './weigh-shown';
import type { WeighPreview } from './weigh-types';
import { weighView } from './weigh-view';

export interface QuestionSources {
  values: Signal<WeighValues | null>;

  /** The server's answer for what is in the fields. */
  preview: Signal<WeighPreview | null>;

  printId: () => string | null;

  words: () => { save: string; cancel: string } | null;

  /** The numbered slot the spool is in. */
  slot: () => number | null;
}

export function createQuestion(sources: QuestionSources) {
  const { values, preview } = sources;
  const memory = signal(NOTHING_SHOWN);

  const shown = computed(() => {
    const kept = memory();

    return kept.spoolId === values()?.spoolId ? kept : NOTHING_SHOWN;
  });

  const view = computed(() =>
    weighView({
      preview: preview(),
      asked: shown().weight === values()?.weight ? shown().preview : null,
      running: shown().running,
      measured: shown().measured,
      when: values()?.when ?? null,
      useForPrint: values()?.useForPrint ?? true,
      printId: sources.printId(),
      words: sources.words(),
      slot: sources.slot(),
    }),
  );

  return {
    view,
    shown,

    remember(answer: WeighPreview): void {
      const weight = untracked(values)?.weight ?? '';

      memory.update((kept) => withPreview(kept, answer, weight));
    },

    forget: () => memory.set(NOTHING_SHOWN),

    /** What the page showed, for the save. */
    seen(): Seen {
      const { running, measured, attemptIds } = shown();
      const asked = running ? 'print_running' : measured ? 'measured_print' : null;

      return {
        question: preview()?.question ?? asked,
        attemptId: (running ?? measured)?.attempt_id ?? null,
        attemptIds,
      };
    },
  };
}
