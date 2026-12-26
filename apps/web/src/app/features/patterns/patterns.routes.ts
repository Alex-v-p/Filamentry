import { Routes } from '@angular/router';

import { guardPages } from '../../core/shell/guard-pages';
import { PatternsFrame } from './patterns-frame';

/** The shared pieces in all their states. Registered in development builds only. */
export const patternRoutes: Routes = guardPages([
  {
    path: '',
    component: PatternsFrame,
    children: [
      // There is no overview: `/patterns` alone would be an empty page.
      { path: '', pathMatch: 'full', redirectTo: 'shell' },
      {
        path: 'shell',
        loadComponent: () => import('./shell-patterns').then((module) => module.ShellPatterns),
      },
      {
        path: 'surfaces',
        loadComponent: () =>
          import('./surfaces-patterns').then((module) => module.SurfacesPatterns),
      },
      {
        path: 'forms',
        loadComponent: () => import('./forms-patterns').then((module) => module.FormsPatterns),
      },
      {
        path: 'lists',
        loadComponent: () => import('./lists-patterns').then((module) => module.ListsPatterns),
      },
      {
        path: 'result-form',
        loadComponent: () =>
          import('./result-form-patterns').then((module) => module.ResultFormPatterns),
      },
      {
        path: 'item-history',
        loadComponent: () =>
          import('../activity/item-history/item-history-patterns').then(
            (module) => module.ItemHistoryPatterns,
          ),
      },
      {
        path: 'viewer',
        loadComponent: () => import('./viewer-patterns').then((module) => module.ViewerPatterns),
      },
    ],
  },
]);
