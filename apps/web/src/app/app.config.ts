import { provideHttpClient, withFetch, withInterceptors } from '@angular/common/http';
import {
  ApplicationConfig,
  inject,
  provideBrowserGlobalErrorListeners,
  provideEnvironmentInitializer,
} from '@angular/core';
import { provideRouter, withComponentInputBinding } from '@angular/router';

import { routes } from './app.routes';
import {
  correlationInterceptor,
  csrfInterceptor,
  serverTimeInterceptor,
  sessionInterceptor,
} from './core/api/interceptors';
import { redirectWhenSessionEnds } from './core/auth/session-redirect';
import { ThemeService } from './core/preferences/theme';

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideHttpClient(
      withFetch(),
      withInterceptors([
        correlationInterceptor,
        csrfInterceptor,
        serverTimeInterceptor,
        sessionInterceptor,
      ]),
    ),
    provideRouter(routes, withComponentInputBinding()),
    provideEnvironmentInitializer(() => {
      // Applies the stored theme before the first page is shown.
      inject(ThemeService);
      redirectWhenSessionEnds();
    }),
  ],
};
