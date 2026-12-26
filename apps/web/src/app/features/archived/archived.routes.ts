import { Routes } from '@angular/router';

/** The pages of this destination. */
export const archivedRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    loadComponent: () => import('./archive-page').then((module) => module.ArchivePage),
  },
];
