/** The running print that "When was this right?" is about (H18.18). */
import { signal } from '@angular/core';

import type { components } from '../../../core/api/generated/api';

type PrintInQuestion = components['schemas']['PrintInQuestion'];

/** `clearAnswer`: called when an answer that was given no longer says anything. */
export function createPrintQuestion(clearAnswer: () => void) {
  // It stays shown after the answer. The same print again must not ask for a new preview.
  const print = signal<PrintInQuestion | null>(null, {
    equal: (first, second) =>
      first?.attempt_id === second?.attempt_id && first?.can_have_ended === second?.can_have_ended,
  });

  return {
    print: print.asReadonly(),

    /** Null: the kind of correction doesn't ask. */
    ask(next: PrintInQuestion | null): void {
      const previous = print();
      const isAnotherPrint = previous !== null && previous.attempt_id !== next?.attempt_id;

      if (next === null || isAnotherPrint) {
        clearAnswer();
      }

      print.set(next);
    },
  };
}
