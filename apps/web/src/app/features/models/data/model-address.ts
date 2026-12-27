/** What the address below `/models/:id` asks for: a page, and maybe a drawer on top of it. */
import type { ActivatedRouteSnapshot } from '@angular/router';

export type ModelPageKind = 'model' | 'history' | 'compare';

export type ModelDrawer =
  | { kind: 'edit' }
  | { kind: 'fit'; revisionId: string }
  | { kind: 'one-print'; printId: string }
  | { kind: 'change-print'; printId: string }
  | { kind: 'add-revision' }
  | { kind: 'add-files' }
  | { kind: 'print-again' };

export type ModelDrawerKind = ModelDrawer['kind'];

export interface ModelAddress {
  page: ModelPageKind;

  drawer: ModelDrawer | null;

  /** `?rev=`: only which revision is shown. */
  revisionId: string | undefined;

  query: Record<string, string>;
}

/** `child` is the route below `:id`; `data.page` and `data.drawer` come from the route table. */
export function modelAddress(child: ActivatedRouteSnapshot): ModelAddress {
  const page = (child.data['view'] as ModelPageKind | undefined) ?? 'model';
  const kind = child.data['drawer'] as ModelDrawerKind | undefined;
  const revisionId = child.queryParamMap.get('rev') ?? undefined;
  const query = Object.fromEntries(
    child.queryParamMap.keys.map((name) => [name, child.queryParamMap.get(name)!]),
  );

  return { page, drawer: kind ? drawerOf(kind, child) : null, revisionId, query };
}

function drawerOf(kind: ModelDrawerKind, route: ActivatedRouteSnapshot): ModelDrawer {
  const revisionId = route.paramMap.get('rid') ?? '';
  const printId = route.paramMap.get('pid') ?? '';

  switch (kind) {
    case 'fit':
      return { kind, revisionId };
    case 'one-print':
    case 'change-print':
      return { kind, printId };
    default:
      return { kind };
  }
}
