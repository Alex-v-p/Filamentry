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
  {
    path: ':importId',
    loadComponent: () => import('./review/review-page').then((module) => module.ReviewPage),
  },
];
