/** The one form "Edit" (M6, M8): its values and what is sent. */
import type { components } from '../../../core/api/generated/api';
import type { ModelHead } from '../data/model-types';

export interface EditValues {
  name: string;

  description: string;

  otherNames: readonly string[];

  collections: readonly string[];

  tags: readonly string[];

  creator: string;

  link: string;

  licence: string;

  notes: string;
}

/** Two names are the same when they only differ in capitals or spaces around them. */
export function addName(names: readonly string[], typed: string): readonly string[] {
  const name = typed.trim();
  const isThere = names.some((one) => one.toLocaleLowerCase() === name.toLocaleLowerCase());

  return name === '' || isThere ? names : [...names, name];
}

export function sameNames(first: readonly string[], second: readonly string[]): boolean {
  const sorted = (names: readonly string[]) => JSON.stringify([...names].sort());

  return sorted(first) === sorted(second);
}

export function hasSeveralLinks(model: ModelHead): boolean {
  return model.links.length > 1;
}

export function editValues(model: ModelHead): EditValues {
  return {
    name: model.name,
    description: model.description ?? '',
    otherNames: model.other_names,
    collections: model.collections.map((one) => one.name),
    tags: model.tags
      .filter((tag) => tag.state !== 'suggested' && tag.state !== 'rejected')
      .map((tag) => tag.tag),
    creator: model.creator ?? '',
    link: hasSeveralLinks(model) ? '' : (model.links[0]?.url ?? ''),
    licence: model.licence ?? '',
    notes: model.notes ?? '',
  };
}

/** With several links the field is left out, so that saving changes none of them. */
export function editBody(
  values: EditValues,
  basis: string,
  severalLinks: boolean,
): components['schemas']['DetailsForm'] {
  const text = (value: string) => value.trim() || null;

  return {
    basis,
    name: values.name.trim(),
    description: text(values.description),
    creator: text(values.creator),
    licence: text(values.licence),
    notes: text(values.notes),
    other_names: [...values.otherNames],
    collections: [...values.collections],
    tags: [...values.tags],
    ...(severalLinks ? {} : { link: values.link.trim() || null }),
  };
}
