import { isDevMode } from '@angular/core';
import { Routes } from '@angular/router';

import {
  loadSession,
  requireSignedIn,
  requireSignedOut,
  stayWhileSigningIn,
} from './core/auth/guards';
import { shellRoutes } from './core/shell/shell.routes';
import { provideDeviceCopyClearing } from './features/library/data/clear-device-copy';

export const routes: Routes = [
  {
    path: 'sign-in',
    canActivate: [requireSignedOut],
    loadComponent: () =>
      import('./features/sign-in/sign-in-page').then((module) => module.SignInPage),
  },
  {
    path: 'setup',
    canActivate: [loadSession],
    loadComponent: () => import('./features/sign-in/setup-page').then((module) => module.SetupPage),
  },
  // Public: it helps with signing in, so it opens without a session and without the server.
  {
    path: 'guide',
    loadComponent: () => import('./features/guide/guide-page').then((module) => module.GuidePage),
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
    canActivateChild: [stayWhileSigningIn],
    canDeactivate: [stayWhileSigningIn],
    // Signing out empties the library kept on this device, also when the library never opened.
    providers: [provideDeviceCopyClearing()],
    loadComponent: () => import('./core/shell/shell').then((module) => module.Shell),
    children: shellRoutes,
  },
];
