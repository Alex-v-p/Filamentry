import { Routes } from '@angular/router';

export const importsRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    loadComponent: () => import('./list/all-imports-page').then((module) => module.AllImportsPage),
  },
  {
    path: 'review',
    loadComponent: () =>
      import('./several/review-several-page').then((module) => module.ReviewSeveralPage),
  },
];
