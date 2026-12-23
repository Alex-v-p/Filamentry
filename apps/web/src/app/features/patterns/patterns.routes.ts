import { Routes } from '@angular/router';

import { guardPages } from '../../core/shell/guard-pages';

/** The shared pieces in all their states. Registered in development builds only. */
export const patternRoutes: Routes = guardPages([
  {
    path: 'shell',
    loadComponent: () => import('./shell-patterns').then((module) => module.ShellPatterns),
  },
  {
    path: 'surfaces',
    loadComponent: () => import('./surfaces-patterns').then((module) => module.SurfacesPatterns),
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
    path: 'viewer',
    loadComponent: () => import('./viewer-patterns').then((module) => module.ViewerPatterns),
  },
]);
