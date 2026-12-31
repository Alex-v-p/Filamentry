import { Signal, computed } from '@angular/core';
import { Observable } from 'rxjs';

import { Resource, createResource } from './resource';

/** The list shape of every collection endpoint. */
export interface Page<Item> {
  items: Item[];
  total: number;
  limit: number;
  offset: number;
}

export interface PageRequest {
  limit: number;
  offset: number;
}

export interface ListResourceOptions<Params, Item> {
  params: () => Params | undefined;
  /** Counts from 1, usually the `page` filter of the URL. */
  page: () => number;
  pageSize: number;
  load: (params: Params, page: PageRequest) => Observable<Page<Item>>;
}

export interface ListResource<Item> extends Resource<Page<Item>> {
  readonly items: Signal<Item[]>;
  /** `null` while unknown. */
  readonly total: Signal<number | null>;
  readonly pageCount: Signal<number | null>;
  readonly hasPreviousPage: Signal<boolean>;
  readonly hasNextPage: Signal<boolean>;
  /** The list has entries, but not on this page, for example after deleting the last one. */
  readonly beyondEnd: Signal<boolean>;
}

export function createListResource<Params, Item>(
  options: ListResourceOptions<Params, Item>,
): ListResource<Item> {
  const resource = createResource<{ params: Params; page: number }, Page<Item>>({
    params: () => {
      const params = options.params();

      return params === undefined ? undefined : { params, page: options.page() };
    },
    load: ({ params, page }) =>
      options.load(params, {
        limit: options.pageSize,
        offset: (page - 1) * options.pageSize,
      }),
    isEmpty: (page) => page.total === 0,
    keepPrevious: true,
  });

  const page = resource.data;

  return {
    ...resource,
    items: computed(() => page()?.items ?? []),
    total: computed(() => page()?.total ?? null),
    pageCount: computed(() => {
      const value = page();

      return value ? Math.max(1, Math.ceil(value.total / value.limit)) : null;
    }),
    hasPreviousPage: computed(() => (page()?.offset ?? 0) > 0),
    hasNextPage: computed(() => {
      const value = page();

      return value !== undefined && value.offset + value.items.length < value.total;
    }),
    beyondEnd: computed(() => {
      const value = page();

      return value !== undefined && value.total > 0 && value.items.length === 0;
    }),
  };
}
