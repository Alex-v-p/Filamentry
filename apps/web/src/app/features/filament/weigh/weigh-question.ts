/**
 * The question of the panel and what it draws: which prints the owner was shown, and the answers
 * that go with a save. Every amount and question comes from the server.
 */
import { Signal, computed, signal, untracked } from '@angular/core';

import type { Seen, WeighValues } from './weigh-form';
import { NOTHING_SHOWN, withPreview } from './weigh-shown';
import type { WeighPreview, WeighedWhen } from './weigh-types';
import { weighView } from './weigh-view';

export interface QuestionSources {
  /** What is in the fields, as it would be sent. */
  values: Signal<WeighValues | null>;

  /** The server's answer for what is in the fields. */
  preview: Signal<WeighPreview | null>;

  /** True while the answer for what is in the fields is on its way. */
  isLoading: Signal<boolean>;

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

  /** The latest answer of the server is for the grams that are in the fields now. */
  const isForTheseGrams = computed(() => {
    const now = values();
    const { entered } = shown();

    return !!now && now.weight === entered?.weight && now.tare === entered.tare;
  });

  /** The answer to "When did you weigh it?", only when it is about the print in question. */
  const when = computed<WeighedWhen | null>(() => {
    const answer = values()?.when ?? null;

    return answer && answer.attemptId === shown().running?.attempt_id ? answer.value : null;
  });

  // Legacy drafts may include an old answer. Saving the reading never applies it.
  const useForPrint = computed(() => false);

  /**
   * While another answer is worked out for the same grams, the last one stays on screen, so that
   * no radio moves under the pointer. One from before "When did you weigh it?" was answered says
   * nothing about an answer.
   */
  const drawn = computed(() => {
    const last = shown().preview;
    const isStillGood =
      sources.isLoading() && isForTheseGrams() && last?.question !== 'print_running';

    return preview() ?? (isStillGood ? last : null);
  });

  const view = computed(() =>
    weighView({
      preview: drawn(),
      asked: isForTheseGrams() ? shown().preview : null,
      running: shown().running,
      measured: shown().measured,
      when: when(),
      useForPrint: useForPrint(),
      printId: sources.printId(),
      words: sources.words(),
      slot: sources.slot(),
    }),
  );

  return {
    view,
    shown,
    when,
    useForPrint,

    remember(answer: WeighPreview): void {
      const now = untracked(values);

      // An answer about another spool says nothing about this one.
      if (!now || answer.spool.id !== now.spoolId) {
        return;
      }

      const entered = { weight: now.weight, tare: now.tare };
      const answered = {
        when: now.when?.attemptId ?? null,
        use: now.useForPrint?.attemptId ?? null,
      };

      memory.update((kept) => withPreview(kept, answer, entered, answered));
    },

    forget: () => memory.set(NOTHING_SHOWN),

    /** The answers that are about another print than the one in question, or can't be given now. */
    outdated(): { when: boolean; useForPrint: boolean } {
      const answers = values();
      const { running, measured } = shown();
      const isPossible = answers?.when?.value !== 'after_end' || !!running?.can_have_ended;

      // D4 I461: the server stops listing an ended print once the timing answer
      // settles its question. Saving still needs that answer to place the reading.
      return {
        when:
          !!answers?.when &&
          (running
            ? when() === null || !isPossible
            : measured?.attempt_id === answers.when.attemptId),
        useForPrint:
          !!answers?.useForPrint &&
          measured !== null &&
          answers.useForPrint.attemptId !== measured.attempt_id,
      };
    },

    /** What the page showed, for the save. */
    seen(): Seen {
      const { running, attemptIds } = shown();
      const isForThese = isForTheseGrams();
      const answeredPrint = values()?.when?.attemptId ?? null;

      // "Yes" is about the grams on screen, so it doesn't count for a weight typed after them.
      const measured = !answeredPrint && isForThese ? shown().measured : null;
      const latest = isForThese ? (shown().preview?.question ?? null) : null;
      const answered = running ? 'print_running' : measured ? 'measured_print' : null;

      return {
        question: latest ?? answered,
        attemptId: answeredPrint ?? running?.attempt_id ?? measured?.attempt_id ?? null,
        attemptIds,
        useForPrint: measured ? useForPrint() : null,
      };
    },
  };
}

export type WeighQuestionState = ReturnType<typeof createQuestion>;
