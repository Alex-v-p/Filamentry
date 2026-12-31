import type { ActivatedRouteSnapshot } from '@angular/router';
import { describe, expect, it } from 'vitest';

import { modelsRoutes } from '../models.routes';
import { modelAddress } from './model-address';

function snapshot(
  data: Record<string, string>,
  params: Record<string, string> = {},
  query: Record<string, string> = {},
): ActivatedRouteSnapshot {
  const map = (values: Record<string, string>) => ({
    get: (name: string) => values[name] ?? null,
    keys: Object.keys(values),
  });

  return { data, paramMap: map(params), queryParamMap: map(query) } as never;
}

describe('the address of a model', () => {
  it('names the drawer and what it is about', () => {
    const address = modelAddress(snapshot({ drawer: 'fit' }, { rid: 'r1' }, { rev: 'r2' }));

    expect(address.drawer).toEqual({ kind: 'fit', revisionId: 'r1' });
    expect(address.revisionId).toBe('r2');
    expect(address.page).toBe('model');
  });

  it('has a route for every address of the design', () => {
    const paths = modelsRoutes[0].children![0].children!.map((route) => route.path);

    expect(paths).toEqual(
      expect.arrayContaining([
        '',
        'edit',
        'revisions/new',
        'revisions/:rid/fit',
        'files/new',
        'compare',
        'prints',
        'prints/:pid',
        'prints/:pid/edit',
        'print',
        '**',
      ]),
    );
  });
});
