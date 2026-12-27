import { Routes } from '@angular/router';

/** The pages of this destination (docs/design/D7.md). Fixed paths come before `:id`. */
export const alertsRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    loadComponent: () => import('./inbox/inbox-page').then((module) => module.InboxPage),
  },
  {
    path: 'settings',
    loadComponent: () => import('./kinds/kinds-page').then((module) => module.KindsPage),
  },
  {
    path: 'detection',
    loadComponent: () =>
      import('./detection/detection-page').then((module) => module.DetectionPage),
  },
  {
    path: 'detection/trial',
    loadComponent: () => import('./trial/trial-page').then((module) => module.TrialPage),
  },
  {
    path: 'detection/trial/label',
    loadComponent: () =>
      import('./trial/trial-label-page').then((module) => module.TrialLabelPage),
  },
  {
    path: 'detection/trial/wrong',
    loadComponent: () =>
      import('./trial/trial-wrong-page').then((module) => module.TrialWrongPage),
  },
  {
    path: ':id',
    loadComponent: () => import('./review/review-page').then((module) => module.ReviewPage),
  },
];
