import { Routes } from '@angular/router';

/** The pages of this destination. */
export const storageRoutes: Routes = [
  {
    path: '',
    loadComponent: () => import('./storage-page').then((module) => module.StoragePage),
  },
];
