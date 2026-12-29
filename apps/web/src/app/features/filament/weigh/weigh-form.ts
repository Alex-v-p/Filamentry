/** The values of the weigh panel and what is sent of them. */
import { validate } from '@angular/forms/signals';
import type { Observable } from 'rxjs';
import { of } from 'rxjs';

import type { WeighResult } from '../data/filament-types';
import { createEditForm } from '../../../shared/ui/forms';
import { EMPTY_SPOOL_WEIGHT, SCALE_WEIGHT, readGrams } from './grams-entry';
import type { WeighQuestion, WeighRequest, WeighedWhen } from './weigh-types';

/** What the page showed when Save was pressed; the server asks again when it saw less. */
export interface Seen {
  question: WeighQuestion | null;

  /** The print that the answer is about. */
  attemptId: string | null;

  attemptIds: string[];

  /** The answer for the grams that were on screen; null when no such question was. */
  useForPrint: boolean | null;
}

export const NOTHING_SEEN: Seen = {
  question: null,
  attemptId: null,
  attemptIds: [],
  useForPrint: null,
};

/** An answer only counts for the print that the question was about. */
export interface AnswerAboutPrint<Value> {
  attemptId: string;

  value: Value;
}

export interface WeighValues {
  spoolId: string | null;

  /** As typed; `readGrams` turns it into grams. */
  weight: string;

  tare: string;

  when: AnswerAboutPrint<WeighedWhen> | null;

  /** Retained for drafts from before usage became a separate action. */
  useForPrint: AnswerAboutPrint<boolean> | null;

  isHeavierRight: boolean;

  seen: Seen;

  forAttemptId: string | null;
}

export function emptyValues(spoolId: string | null, forAttemptId: string | null): WeighValues {
  return {
    spoolId,
    weight: '',
    tare: '',
    when: null,
    useForPrint: null,
    isHeavierRight: false,
    seen: NOTHING_SEEN,
    forAttemptId,
  };
}

/** What was shown only counts when saving; a preview asks the question anew. */
export function previewRequest(values: WeighValues): WeighRequest {
  const { when, useForPrint } = values;

  return weighRequest({
    ...values,
    seen: {
      ...NOTHING_SEEN,
      attemptId: (when ?? useForPrint)?.attemptId ?? null,
      useForPrint: when ? null : (useForPrint?.value ?? null),
    },
  });
}

export const READING_ONLY = {
  weight_only: true,
  retain_uncounted: true,
  override_tokens: [] as string[],
} as const;

export function weighRequest(values: WeighValues, tokens: string[] = []): WeighRequest {
  return {
    ...READING_ONLY,
    override_tokens: tokens,
    gross_g: readGrams(values.weight, SCALE_WEIGHT).value,
    tare_g: readGrams(values.tare, EMPTY_SPOOL_WEIGHT).value,
    corrects_amount: false,
    when: values.when?.value ?? (values.seen.question === 'print_running' ? 'not_sure' : null),
    use_for_print: false,
    heavier_is_right: false,
    seen_question: values.seen.question,
    seen_attempt_id: values.seen.attemptId,
    seen_attempt_ids: values.seen.attemptIds,
    for_attempt_id: values.forAttemptId,
  };
}

export interface WeighFormOptions {
  id: string;

  values: WeighValues;

  send: (spoolId: string, request: WeighRequest, key: string) => Observable<WeighResult>;

  /** "Black B", for "the weight of Black B". */
  spoolName: () => string;

  reopen: () => void;

  saved: (result: WeighResult) => void;

  /** It turned out to be stored after the panel was closed. */
  savedAfterClosing: (result: WeighResult) => void;
}

/** Call in an injection context. */
export function createWeighForm(options: WeighFormOptions) {
  // Which spool it is and what was shown aren't changes: only what the owner types or answers is.
  const same = () => true;

  return createEditForm<WeighValues, WeighResult>({
    id: options.id,
    record: { values: options.values, version: null },
    fields: {
      spoolId: { label: 'Spool', noun: 'the spool', same },
      weight: { label: 'Weight on the scale', noun: 'the weight' },
      tare: { label: 'Empty spool', noun: 'the empty weight' },
      when: { label: 'When did you weigh it?', noun: 'the answer' },
      useForPrint: { label: 'Use for the print', noun: 'the answer' },
      isHeavierRight: { label: 'It’s right', noun: 'the answer', same },
      seen: { label: 'Seen', noun: 'the answer', same },
      forAttemptId: { label: 'Print', noun: 'the print', same },
    },
    rules: (path) => {
      validate(path.spoolId, ({ value }) =>
        value() ? null : { kind: 'required', message: 'Choose the spool you weighed.' },
      );
      validate(path.weight, ({ value }) => {
        const { problem } = readGrams(value(), SCALE_WEIGHT);

        return problem ? { kind: 'grams', message: problem } : null;
      });
      validate(path.tare, ({ value }) => {
        const { problem } = readGrams(value(), EMPTY_SPOOL_WEIGHT);

        return problem ? { kind: 'grams', message: problem } : null;
      });
    },
    send: ({ values, idempotencyKey, override_tokens }) =>
      options.send(values.spoolId!, weighRequest(values, override_tokens), idempotencyKey),
    readStored: (result) => of(result as unknown as WeighResult),
    whenClosed: {
      name: () => `the weight of ${options.spoolName()}`,
      about: `Weight of ${options.spoolName()}`,
      title: ({ weight }) => `${weight} g`,
      reopen: options.reopen,
      saved: options.savedAfterClosing,
    },
    onSaved: options.saved,
  });
}

export type WeighForm = ReturnType<typeof createWeighForm>;
