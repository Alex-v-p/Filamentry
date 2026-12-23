import { isDevMode } from '@angular/core';
import { Routes } from '@angular/router';

import { requireSetup, requireSignedIn, requireSignedOut } from './core/auth/guards';
import { shellRoutes } from './core/shell/shell.routes';

export const routes: Routes = [
  {
    path: 'sign-in',
    canActivate: [requireSignedOut],
    loadComponent: () =>
      import('./features/sign-in/sign-in-page').then((module) => module.SignInPage),
  },
  {
    path: 'setup',
    canActivate: [requireSetup],
    loadComponent: () => import('./features/sign-in/setup-page').then((module) => module.SetupPage),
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
  {
    path: '',
    canActivate: [requireSignedIn],
    loadComponent: () => import('./core/shell/shell').then((module) => module.Shell),
    children: shellRoutes,
  },
];
