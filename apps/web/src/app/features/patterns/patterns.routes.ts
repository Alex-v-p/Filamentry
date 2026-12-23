import { Routes } from '@angular/router';

/** The shared pieces in all their states. Registered in development builds only. */
export const patternRoutes: Routes = [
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
];
