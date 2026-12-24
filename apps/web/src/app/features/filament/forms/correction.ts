/** The rules and words of "Correct the amount" and "Enter a rough amount" (H18.6 to H18.20). */
import type { components } from '../../../core/api/generated/api';
import type { Choice } from '../../../shared/ui/forms';
import { onSpoolText, roundedGrams } from '../text/amount-text';
import { whenAnswers } from '../text/when-answers';
import { SpoolPageData, stillFitsSentence } from './plan-words';
import { addGrams, exactGrams, isLess, isPositive, takeGrams } from './preview-grams';

type Schemas = components['schemas'];

export type WeighPreview = Schemas['WeighPreview'];

export type WeighedWhen = Schemas['WeighedWhen'];

/** 'rough' is the dialog of a spool with an unknown amount; the others are its three answers. */
export type CorrectionKind = 'disposal' | 'receipt' | 'correction' | 'rough';

export interface CorrectionValues {
  kind: CorrectionKind | null;

  grams: string | null;

  note: string;

  when: WeighedWhen | null;

  /** The print that `when` is about, kept with it for a form that is opened again. */
  answeredPrint: string | null;
}

/** These are a new amount, which the server previews and may ask a question about. */
export function isNewAmount(kind: CorrectionKind | null): boolean {
  return kind === 'correction' || kind === 'rough';
}

export function kindChoices(page: SpoolPageData | undefined): Choice<CorrectionKind>[] {
  const isEmpty =
    !!page &&
    (page.amount.certainty === 'probably_empty' ||
      (page.amount.net_g !== null && !isPositive(page.amount.net_g)));

  return [
    {
      value: 'disposal',
      text: 'I threw some away or cut it off',
      unavailable: isEmpty ? 'There’s nothing left to take off' : undefined,
    },
    { value: 'receipt', text: 'I added filament' },
    { value: 'correction', text: 'The number was wrong' },
  ];
}

export function gramsLabel(kind: CorrectionKind | null): string {
  switch (kind) {
    case 'receipt':
      return 'How much did you add?';
    case 'correction':
      return 'How much is really on it?';
    case 'rough':
      return 'About how much?';
    default:
      return 'How much?';
  }
}

/** The weigh panel's answers, each as one line (H18.18). */
export function whenChoices(canHaveEnded: boolean): Choice<WeighedWhen>[] {
  return whenAnswers(canHaveEnded).map(({ value, text, detail }) => {
    if (value === 'after_start') {
      return { value, text: `${text}. ${detail}` };
    }

    return {
      value,
      text: value === 'not_sure' ? `${text}. Your number is kept but not counted` : text,
    };
  });
}

/** The button says what happens. */
export function buttonText({ kind, grams, when }: CorrectionValues): string {
  // An answer only counts for the kinds that ask the question.
  if (when === 'not_sure' && isNewAmount(kind)) {
    return 'Save, not counted';
  }

  if (kind === 'rough') {
    return 'Save rough amount';
  }

  if (!kind || grams === null) {
    return 'Set the amount';
  }

  const amount = exactGrams(grams);

  if (kind === 'disposal') {
    return `Take off ${amount}`;
  }

  return kind === 'receipt' ? `Add ${amount}` : `Set to ${amount}`;
}

/** "Black A only holds 192 g. Enter less, or weigh it." Null while it can be taken off. */
export function tooMuchText(page: SpoolPageData, grams: string | null): string | null {
  const net = page.amount.net_g;

  if (net === null || !isLess(net, grams)) {
    return null;
  }

  return `${page.spool.label} only holds ${exactGrams(net)}. Enter less, or weigh it.`;
}

/**
 * "Black A goes from 192 g to 187 g." and what that means for the plan. Null until it can be told.
 */
export function effectText(
  values: CorrectionValues,
  page: SpoolPageData,
  preview: WeighPreview | undefined,
): string | null {
  const { kind, grams } = values;
  const label = page.spool.label;

  if (!kind || grams === null || kind === 'rough') {
    return null;
  }

  if (kind === 'correction') {
    const after = preview?.after;

    if (!after) {
      return null;
    }

    if (after.certainty === 'at_most') {
      return `${label} then has ${onSpoolText(after).replace('At most', 'at most')}.`;
    }

    // What the plan needs after this save, which can differ from what it needs now.
    return sentences(label, preview.before.net_g, after.net_g, page, after);
  }

  const before = page.amount.net_g;

  if (kind === 'disposal' && tooMuchText(page, grams)) {
    return null;
  }

  const after = kind === 'disposal' ? takeGrams(before, grams) : addGrams(before, grams);

  return sentences(label, before, after, page);
}

function sentences(
  label: string,
  before: string | null,
  after: string | null,
  page: SpoolPageData,
  plannedWith: SpoolPageData['amount'] = page.amount,
): string | null {
  if (before === null || after === null) {
    return null;
  }

  const from = roundedGrams(before, 'onSpool');
  const to = roundedGrams(after, 'onSpool');
  const plan = stillFitsSentence(page, after, plannedWith);

  return `${label} goes from ${from} to ${to}.${plan ? ` ${plan}` : ''}`;
}
