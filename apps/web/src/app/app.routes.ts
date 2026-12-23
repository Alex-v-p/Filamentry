import { isDevMode } from '@angular/core';
import { Routes } from '@angular/router';

/** The shell and the destinations arrive with the approved design (D0 and later). */
export const routes: Routes = [
  {
    path: '',
    loadComponent: () => import('./features/start/start').then((module) => module.Start),
  },
  ...(isDevMode()
    ? [
        {
          path: 'patterns',
          loadChildren: () =>
            import('./features/patterns/patterns.routes').then((module) => module.patternRoutes),
        },
      ]
    : []),
];
