import { isDevMode } from '@angular/core';
import { Routes } from '@angular/router';

import {
  loadSession,
  requireSignedIn,
  requireSignedOut,
  stayWhileSigningIn,
} from './core/auth/guards';
import { markLoadFailures } from './core/page-load-failure';
import { shellRoutes } from './core/shell/shell.routes';
import { provideDeviceCopyClearing } from './features/library/data/clear-device-copy';
import { SetupPage } from './features/sign-in/setup-page';
import { SignInPage } from './features/sign-in/sign-in-page';

export const routes: Routes = markLoadFailures([
  // Sign-in and setup come with the app's first files, never lazy: when a session ends, the app's
  // other files may not load any more.
  {
    path: 'sign-in',
    canActivate: [requireSignedOut],
    component: SignInPage,
  },
  {
    path: 'setup',
    canActivate: [loadSession],
    component: SetupPage,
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
]);
