import { Routes } from '@angular/router';

/** The pages of this destination. */
export const activityRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    loadComponent: () => import('./activity-page').then((module) => module.ActivityPage),
  },
];
