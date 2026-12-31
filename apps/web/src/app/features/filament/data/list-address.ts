/** The filters, order and length of the list as they stand in the address (D4, "List"). */
import type { Params } from '@angular/router';

import type { FilamentView } from './filament-types';

export const SORTS = ['plan', 'name', 'free', 'least', 'weighed', 'added'] as const;

export type Sort = (typeof SORTS)[number];

/** "Show 24 more". */
export const SHOWN_STEP = 24;

/** Every filter named, so that nobody has to ask what is missing. */
export interface ListView {
  q: string;

  material: string[];

  colour: string[];

  /** At least this much free to use, in grams as text; null without that filter. */
  free: string | null;

  needs: boolean;

  loaded: boolean;

  usedup: boolean;

  sort: Sort;
}

export const EMPTY_VIEW: ListView = {
  q: '',
  material: [],
  colour: [],
  free: null,
  needs: false,
  loaded: false,
  usedup: false,
  sort: 'plan',
};

function values(query: Params, name: string): string[] {
  const value = query[name];

  if (value === undefined || value === null || value === '') {
    return [];
  }

  return Array.isArray(value) ? value : [String(value)];
}

export function viewFromQuery(query: Params): ListView {
  const sort = values(query, 'sort')[0] as Sort;
  const free = values(query, 'free')[0] ?? null;

  return {
    q: values(query, 'q')[0] ?? '',
    material: values(query, 'material'),
    colour: values(query, 'colour'),
    free: free !== null && /^\d{1,4}(\.\d{1,2})?$/.test(free) ? free : null,
    needs: values(query, 'needs')[0] === '1',
    loaded: values(query, 'loaded')[0] === '1',
    usedup: values(query, 'usedup')[0] === '1',
    sort: SORTS.includes(sort) ? sort : 'plan',
  };
}

export function shownFromQuery(query: Params): number {
  const shown = Number(values(query, 'shown')[0] ?? SHOWN_STEP);

  return Number.isInteger(shown) && shown > SHOWN_STEP
    ? Math.ceil(shown / SHOWN_STEP) * SHOWN_STEP
    : SHOWN_STEP;
}

/** What goes in the address: defaults are left out. */
export function queryFromView(view: ListView, shown = SHOWN_STEP): Params {
  const query: Params = {};

  if (view.q) {
    query['q'] = view.q;
  }

  if (view.material.length) {
    query['material'] = view.material;
  }

  if (view.colour.length) {
    query['colour'] = view.colour;
  }

  if (view.free !== null) {
    query['free'] = view.free;
  }

  for (const flag of ['needs', 'loaded', 'usedup'] as const) {
    if (view[flag]) {
      query[flag] = '1';
    }
  }

  if (view.sort !== 'plan') {
    query['sort'] = view.sort;
  }

  if (shown > SHOWN_STEP) {
    query['shown'] = String(shown);
  }

  return query;
}

/** The request for the server. */
export function serverView(view: ListView): FilamentView {
  return { ...queryFromView(view), material: view.material, colour: view.colour };
}

/** A search or a filter is on; "used up" adds rows and narrows nothing. */
export function isNarrowed(view: ListView): boolean {
  return (
    !!view.q.trim() ||
    view.material.length > 0 ||
    view.colour.length > 0 ||
    view.free !== null ||
    view.needs ||
    view.loaded
  );
}

/** Search and filters off; the order and the used up spools stay as they are. */
export function withoutFilters(view: ListView): ListView {
  return { ...EMPTY_VIEW, sort: view.sort, usedup: view.usedup };
}
