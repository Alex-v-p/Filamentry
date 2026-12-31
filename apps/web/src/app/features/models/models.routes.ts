import type { Route, Routes } from '@angular/router';

// Not from the index file: the route table is in the first download.
import { leavePageGuard } from '../../shared/ui/surface/leave-page';
import type { ModelDrawerKind, ModelPageKind } from './data/model-address';

/** A drawer has an address, and `ModelFrame` opens it over the model page. */
function drawer(path: string, kind: ModelDrawerKind): Route {
  return { path, canDeactivate: [leavePageGuard], data: { drawer: kind }, children: [] };
}

function page(path: string, view: ModelPageKind): Route {
  return { path, data: { view }, children: [] };
}

export const modelsRoutes: Routes = [
  {
    path: ':id',
    children: [
      {
        path: '',
        loadComponent: () => import('./page/model-route').then((module) => module.ModelRoute),
        children: [
          { path: '', pathMatch: 'full', children: [] },
          drawer('edit', 'edit'),
          drawer('revisions/new', 'add-revision'),
          drawer('revisions/:rid/fit', 'fit'),
          drawer('files/new', 'add-files'),
          drawer('print', 'print-again'),
          page('compare', 'compare'),
          page('prints', 'history'),
          drawer('prints/:pid', 'one-print'),
          drawer('prints/:pid/edit', 'change-print'),
          // Anything else shows the model page.
          { path: '**', children: [] },
        ],
      },
    ],
  },
];
