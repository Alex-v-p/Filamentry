import type { CanMatchFn, Route, Routes } from '@angular/router';

// Not from the index file: the route table is in the first download.
import { leavePageGuard } from '../../shared/ui/surface/leave-page';
import type { DrawerAddress } from './page/filament-address';

const isSlot: CanMatchFn = (_route, segments) => /^([1-9]\d*|holder)$/.test(segments[1].path);

/** A drawer has an address, and `FilamentFrame` opens it over the page it was opened from. */
function drawer(path: string, kind: DrawerAddress['kind'], canMatch: CanMatchFn[] = []): Route {
  return {
    path,
    canMatch,
    canDeactivate: [leavePageGuard],
    data: { drawer: kind },
    children: [],
  };
}

export const filamentRoutes: Routes = [
  {
    path: 'labels',
    canDeactivate: [leavePageGuard],
    data: {
      page: { title: 'Spool labels', kind: 'inside', destination: 'filament', up: '/filament' },
    },
    loadComponent: () => import('./labels/labels-page').then((module) => module.LabelsPage),
  },
  {
    path: '',
    loadComponent: () => import('./page/filament-frame').then((module) => module.FilamentFrame),
    children: [
      { path: '', pathMatch: 'full', children: [] },
      drawer('weigh', 'weigh'),
      drawer('add', 'add'),
      drawer('slots/:slot', 'slot', [isSlot]),
      { path: 'spools/:id', children: [] },
      drawer('spools/:id/edit', 'edit'),
    ],
  },
];
