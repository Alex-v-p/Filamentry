import { CanDeactivateFn, Routes } from '@angular/router';

import type { AddPage } from './page/add-page';

const askWhileUploading: CanDeactivateFn<AddPage> = (page) => page.mayLeave();

export const addRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    canDeactivate: [askWhileUploading],
    loadComponent: () => import('./page/add-page').then((module) => module.AddPage),
  },
  // Before the ID of an import, which would take it for one.
  {
    path: 'link',
    loadComponent: () => import('./link/link-page').then((module) => module.LinkPage),
  },
  {
    path: ':importId',
    loadComponent: () => import('./questions/import-page').then((module) => module.ImportPage),
  },
  {
    path: ':importId/parts',
    loadComponent: () => import('./parts/parts-page').then((module) => module.PartsPage),
  },
  {
    path: ':importId/details',
    loadComponent: () => import('./parts/details-page').then((module) => module.DetailsPage),
  },
  {
    path: ':importId/estimates',
    loadComponent: () =>
      import('./estimates/estimates-page').then((module) => module.EstimatesPage),
  },
];
