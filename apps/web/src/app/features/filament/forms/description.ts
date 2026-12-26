/** What the owner says about a spool: the fields that adding and editing share (D4). */
import { SchemaPath, SchemaPathTree, validate } from '@angular/forms/signals';

import type { components } from '../../../core/api/generated/api';
import type { FieldDescriptions, FilamentColour } from '../../../shared/ui/forms';
import { lengthProblem, nameRule } from '../../../shared/ui/forms/values/text-rules';
import { SWATCHES } from '../../../shared/ui/forms/values/colour';
import { sameGrams } from '../../../shared/ui/forms/values/grams-text';
import { isLess, isPositive } from '../text/compare-grams';

export const OTHER = 'Other';

export const MATERIALS = ['PETG', 'PLA', OTHER] as const;

export const COLOURS = ['Black', 'White', 'Orange', OTHER] as const;

export const LONGEST_NAME = 60;

const LONGEST_MATERIAL = 20;

const PRICE_PATTERN = /^\d{1,4}([.,]\d{1,2})?$/;

export interface DescriptionValues {
  name: string;

  /** 'PETG', 'PLA' or 'Other'; null until chosen. */
  material: string | null;

  materialOther: string;

  /** 'Black', 'White', 'Orange' or 'Other'; null until chosen. */
  colour: string | null;

  otherColour: FilamentColour | null;

  brand: string;

  family: string;

  finish: string;

  lot: string;

  price: string;

  full: string | null;
}

export const EMPTY_DESCRIPTION: DescriptionValues = {
  name: '',
  material: null,
  materialOther: '',
  colour: null,
  otherColour: null,
  brand: '',
  family: '',
  finish: '',
  lot: '',
  price: '',
  full: '1000.00',
};

export const DESCRIPTION_FIELDS: FieldDescriptions<DescriptionValues> = {
  name: { label: 'Name', noun: 'the name' },
  material: { label: 'Material', noun: 'the material' },
  materialOther: { label: 'Other material', noun: 'the material' },
  colour: { label: 'Colour', noun: 'the colour' },
  otherColour: {
    label: 'Other colour',
    noun: 'the colour',
    show: (colour) => colour?.name ?? 'Unknown',
    same: (first, second) => first?.name === second?.name && first?.hex === second?.hex,
  },
  brand: { label: 'Brand', noun: 'the brand' },
  family: { label: 'Family', noun: 'the family' },
  finish: { label: 'Finish', noun: 'the finish' },
  lot: { label: 'Lot', noun: 'the lot' },
  price: { label: 'Price', noun: 'the price' },
  full: { label: 'Full spool holds', noun: 'what a full spool holds', same: sameGrams },
};

type SpoolView = components['schemas']['SpoolView'];

/** What a stored spool doesn't know. Editing it may leave that unknown. */
export interface UnknownBefore {
  colour: () => boolean;

  full: () => boolean;
}

const ALL_REQUIRED: UnknownBefore = { colour: () => false, full: () => false };

export function descriptionRules(
  path: SchemaPathTree<DescriptionValues>,
  unknownBefore: UnknownBefore = ALL_REQUIRED,
): void {
  nameRule(path.name, 'Give the spool a name.', LONGEST_NAME);

  validate(path.material, ({ value }) =>
    value() === null ? { kind: 'required', message: 'Choose a material.' } : null,
  );

  validate(path.materialOther, ({ value, valueOf }) => {
    if (valueOf(path.material) !== OTHER) {
      return null;
    }

    const text = value().trim();
    const message = text ? lengthProblem(text, LONGEST_MATERIAL) : 'Choose a material.';

    return message ? { kind: 'material', message } : null;
  });

  validate(path.colour, ({ value }) =>
    value() === null && !unknownBefore.colour()
      ? { kind: 'required', message: 'Choose a colour.' }
      : null,
  );

  validate(path.otherColour, ({ value, valueOf }) =>
    valueOf(path.colour) === OTHER && value() === null
      ? { kind: 'required', message: 'Choose a colour.' }
      : null,
  );

  for (const field of [path.brand, path.family, path.finish, path.lot]) {
    optionalText(field);
  }

  validate(path.price, ({ value }) => {
    const text = value().trim();

    return !text || PRICE_PATTERN.test(text)
      ? null
      : { kind: 'price', message: 'Use a number, like 21.99.' };
  });

  validate(path.full, ({ value }) => {
    const grams = value();

    if (grams === null && unknownBefore.full()) {
      return null;
    }

    const isInRange = grams !== null && isPositive(grams) && !isLess(grams, '1');

    return isInRange && !isLess('10000', grams)
      ? null
      : { kind: 'range', message: 'Enter 1 to 10,000 g.' };
  });
}

function optionalText(path: SchemaPath<string>): void {
  validate(path, ({ value }) => {
    const message = lengthProblem(value().trim(), LONGEST_NAME);

    return message ? { kind: 'length', message } : null;
  });
}

/** An existing material is taken over in its own writing: "petg" becomes "PETG". */
export function materialOf(values: DescriptionValues): string {
  if (values.material !== OTHER) {
    return values.material ?? '';
  }

  const typed = values.materialOther.trim();
  const known = MATERIALS.find((one) => one.toLowerCase() === typed.toLowerCase());

  return known && known !== OTHER ? known : typed;
}

export function colourOf(values: DescriptionValues): { name: string; hex: string | null } | null {
  if (values.colour === OTHER) {
    return values.otherColour;
  }

  return SWATCHES.find((swatch) => swatch.name === values.colour) ?? null;
}

/**
 * The body of adding and of changing; an empty field is null, never an empty text. `stored` is the
 * spool that is changed.
 */
export function descriptionBody(values: DescriptionValues, stored?: SpoolView) {
  // An unchanged colour is sent as it is stored, also a colour without a code.
  const colour =
    stored && isSameColour(values, descriptionOf(stored))
      ? { name: stored.colour_name, hex: stored.colour_hex }
      : colourOf(values);
  const text = (typed: string) => typed.trim() || null;

  return {
    label: values.name.trim(),
    material: materialOf(values),
    colour_name: colour?.name ?? null,
    colour_hex: colour?.hex ?? null,
    brand: text(values.brand),
    family: text(values.family),
    finish: text(values.finish),
    lot: text(values.lot),
    price: text(values.price)?.replace(',', '.') ?? null,
    bought_net_g: values.full,
  };
}

function isSameColour(first: DescriptionValues, second: DescriptionValues): boolean {
  return (
    first.colour === second.colour &&
    first.otherColour?.name === second.otherColour?.name &&
    first.otherColour?.hex === second.otherColour?.hex
  );
}

/** A chip stands for a stored colour only when its code is the chip's, or there is none. */
function chipOf(spool: SpoolView): string | null {
  const chip = SWATCHES.find((swatch) => swatch.name === spool.colour_name);
  const isOffered = COLOURS.some((one) => one === chip?.name);
  const hex = spool.colour_hex?.toUpperCase() ?? null;

  return chip && isOffered && (hex === null || hex === chip.hex) ? chip.name : null;
}

export function descriptionOf(spool: SpoolView): DescriptionValues {
  const material = MATERIALS.find((one) => one === spool.material && one !== OTHER);
  const chip = chipOf(spool);
  const otherColour =
    !chip && spool.colour_name
      ? { name: spool.colour_name, hex: (spool.colour_hex ?? '#FFFFFF').toUpperCase() }
      : null;

  return {
    name: spool.label,
    material: material ?? OTHER,
    materialOther: material ? '' : spool.material,
    colour: chip ?? (otherColour ? OTHER : null),
    otherColour,
    brand: spool.brand ?? '',
    family: spool.family ?? '',
    finish: spool.finish ?? '',
    lot: spool.lot ?? '',
    price: spool.price ?? '',
    full: spool.bought_net_g,
  };
}
