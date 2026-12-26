/** Reads an address below `/filament`: which page it shows and which drawer lies over it. */
import type { ActivatedRouteSnapshot, Params } from '@angular/router';

import type { SlotAddress } from '../data/filament-types';

export type DrawerAddress =
  | { kind: 'weigh'; spoolId: string | null }
  | { kind: 'add' }
  | { kind: 'slot'; slot: SlotAddress }
  | { kind: 'edit'; spoolId: string; field: 'price' | null };

/** The page itself: the list, or one spool. */
export interface PageAddress {
  spoolId: string | null;

  query: Params;
}

export type FilamentAddress = { page: PageAddress } | { drawer: DrawerAddress };

export function filamentAddress(route: ActivatedRouteSnapshot): FilamentAddress {
  const { params, queryParams } = route;

  switch (route.data['drawer'] as DrawerAddress['kind'] | undefined) {
    case 'weigh':
      return { drawer: { kind: 'weigh', spoolId: queryParams['spool'] ?? null } };
    case 'add':
      return { drawer: { kind: 'add' } };
    case 'slot': {
      const slot = params['slot'] === 'holder' ? 'holder' : Number(params['slot']);

      return { drawer: { kind: 'slot', slot } };
    }
    case 'edit': {
      const field = queryParams['field'] === 'price' ? 'price' : null;

      return { drawer: { kind: 'edit', spoolId: params['id'], field } };
    }
    default:
      return { page: { spoolId: params['id'] ?? null, query: queryParams } };
  }
}

/** The page under a drawer: the one it was opened from, else the list, or the spool for editing. */
export function pageUnder(drawer: DrawerAddress, previous: PageAddress | null): PageAddress {
  if (drawer.kind !== 'edit') {
    return previous ?? { spoolId: null, query: {} };
  }

  return previous?.spoolId === drawer.spoolId ? previous : { spoolId: drawer.spoolId, query: {} };
}
