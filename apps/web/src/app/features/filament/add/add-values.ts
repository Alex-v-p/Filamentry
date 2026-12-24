/** The form of a new spool: its values, its rules and what it sends (D4, "Add a spool"). */
import { SchemaPathTree, validate } from '@angular/forms/signals';

import type { components } from '../../../core/api/generated/api';
import type { FieldDescriptions } from '../../../shared/ui/forms';
import {
  DESCRIPTION_FIELDS,
  DescriptionValues,
  EMPTY_DESCRIPTION,
  descriptionBody,
  descriptionRules,
} from '../forms/description';
import { isLess } from '../text/compare-grams';
import { exactGrams } from '../text/amount-text';

/** "How much is on it?" */
export type HowMuch = 'weigh' | 'rough' | 'unknown';

export type TareAnswer = 'know' | 'unknown';

export interface AddValues extends DescriptionValues {
  howMuch: HowMuch;

  gross: string | null;

  tareAnswer: TareAnswer;

  tare: string | null;

  /** The spool whose empty weight was taken over: it is then a guess. */
  tareCopiedFrom: string | null;

  /** The grams that were taken over, kept with the form: another number is the owner's own. */
  copiedTare: string | null;

  rough: string | null;

  /**
   * The drawer that the add was sent for, '' for none. Kept with the values, so that an add without
   * an answer is never handed to another drawer.
   */
  askedBy: string;
}

export function emptyValues(name: string, askedBy = ''): AddValues {
  return {
    ...EMPTY_DESCRIPTION,
    name,
    howMuch: 'weigh',
    gross: null,
    tareAnswer: 'know',
    tare: null,
    tareCopiedFrom: null,
    copiedTare: null,
    rough: null,
    askedBy,
  };
}

export const ADD_FIELDS: FieldDescriptions<AddValues> = {
  ...(DESCRIPTION_FIELDS as FieldDescriptions<AddValues>),
  howMuch: { label: 'How much is on it?', noun: 'how much is on it' },
  gross: { label: 'Weight on the scale', noun: 'the weight' },
  tareAnswer: { label: 'Empty spool', noun: 'the empty weight' },
  tare: { label: 'Empty weight', noun: 'the empty weight' },
  tareCopiedFrom: { label: 'Copied from', noun: 'the empty weight' },
  copiedTare: { label: 'Copied weight', noun: 'the empty weight' },
  rough: { label: 'About how much?', noun: 'the amount' },
  // Not the owner's change: it is never listed or asked about.
  askedBy: { label: 'Asked by', noun: 'the spool', same: () => true },
};

const LARGEST_GRAMS = '9999';

const LARGEST_EMPTY_WEIGHT = '2000';

const WEIGHT_MISSING = 'Enter the weight, or choose “I don’t know yet”.';

export function addRules(path: SchemaPathTree<AddValues>): void {
  descriptionRules(path);

  validate(path.gross, ({ value, valueOf }) => {
    if (valueOf(path.howMuch) !== 'weigh') {
      return null;
    }

    const gross = value();
    const tare = valueOf(path.tareAnswer) === 'know' ? valueOf(path.tare) : null;

    if (gross === null) {
      return { kind: 'required', message: WEIGHT_MISSING };
    }

    if (isLess(LARGEST_GRAMS, gross)) {
      return { kind: 'range', message: 'Enter at most 9,999 g.' };
    }

    return isLess(gross, tare)
      ? { kind: 'below', message: `That’s less than the empty spool, ${exactGrams(tare)}.` }
      : null;
  });

  validate(path.tare, ({ value, valueOf }) => {
    const isAsked = valueOf(path.howMuch) === 'weigh' && valueOf(path.tareAnswer) === 'know';
    const tare = value();

    if (!isAsked) {
      return null;
    }

    if (tare === null) {
      return { kind: 'required', message: 'Enter the empty weight, or choose “I don’t know”.' };
    }

    return isLess(LARGEST_EMPTY_WEIGHT, tare)
      ? { kind: 'range', message: 'Enter 0 to 2,000 g.' }
      : null;
  });

  validate(path.rough, ({ value, valueOf }) => {
    if (valueOf(path.howMuch) !== 'rough') {
      return null;
    }

    const rough = value();

    if (rough === null) {
      return { kind: 'required', message: WEIGHT_MISSING };
    }

    return isLess(LARGEST_GRAMS, rough)
      ? { kind: 'range', message: 'Enter at most 9,999 g.' }
      : null;
  });
}

/** An amount that isn't known is left out, so it stays unknown and never becomes 0. */
export function addBody(values: AddValues): components['schemas']['AddSpoolRequest'] {
  const { howMuch, gross, rough } = values;
  const isWeighed = howMuch === 'weigh';
  const tare = isWeighed && values.tareAnswer === 'know' ? values.tare : null;
  let reading: components['schemas']['ReadingRequest'] | null = null;

  if (isWeighed) {
    reading = { gross_g: gross, tare_g: tare };
  } else if (howMuch === 'rough') {
    reading = { rough_net_g: rough };
  }

  return {
    ...descriptionBody(values),
    reading,
    tare_copied_from: tare === null ? null : values.tareCopiedFrom,
  };
}

/** "Black E isn’t added yet." */
export function notAddedSentence(name: string): string {
  const typed = name.trim();

  return typed ? `${typed} isn’t added yet.` : 'This spool isn’t added yet.';
}
