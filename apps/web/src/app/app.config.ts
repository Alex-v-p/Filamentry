import { provideHttpClient, withInterceptors, withXhr } from '@angular/common/http';
import {
  ApplicationConfig,
  inject,
  provideBrowserGlobalErrorListeners,
  provideEnvironmentInitializer,
} from '@angular/core';
import {
  provideRouter,
  withComponentInputBinding,
  withNavigationErrorHandler,
  withRouterConfig,
} from '@angular/router';

import { routes } from './app.routes';
import {
  correlationInterceptor,
  csrfInterceptor,
  serverTimeInterceptor,
  sessionInterceptor,
} from './core/api/interceptors';
import { redirectWhenSessionEnds } from './core/auth/session-redirect';
import { handlePageLoadFailure } from './core/page-load-failure';
import { ThemeService } from './core/preferences/theme';
import { AlertsPopover } from './core/shell/alerts-popover';
import { connectionInterceptor } from './core/shell/connection-interceptor';
import { SEARCH_SUGGESTIONS } from './core/shell/search-suggestions';
import { ALERTS_POPOVER, SURFACE_OPENER } from './core/shell/shell-sources';
import { LibrarySuggestions } from './features/library/search/library-suggestions';
// Not from their index files: this is in the first download, and those bring every field along.
import { FORM_SURFACES } from './shared/ui/forms/pickers/form-surfaces';
import { Surfaces } from './shared/ui/surface/surfaces';
import { UnsavedToast } from './shared/ui/toast/unsaved-toast';

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideHttpClient(
      // Not `fetch`: it can't tell how far an upload is, and that decides whether it still works.
      withXhr(),
      withInterceptors([
        correlationInterceptor,
        csrfInterceptor,
        serverTimeInterceptor,
        sessionInterceptor,
        connectionInterceptor,
      ]),
    ),
    provideRouter(
      routes,
      withComponentInputBinding(),
      // "Keep editing" after Back returns to the page's own step in the history. The default writes
      // the page over the step before it.
      withRouterConfig({ canceledNavigationResolution: 'computed' }),
      withNavigationErrorHandler(handlePageLoadFailure),
    ),
    { provide: SURFACE_OPENER, useExisting: Surfaces },
    { provide: FORM_SURFACES, useExisting: Surfaces },
    { provide: ALERTS_POPOVER, useValue: AlertsPopover },
    { provide: SEARCH_SUGGESTIONS, useExisting: LibrarySuggestions },
    provideEnvironmentInitializer(() => {
      // Applies the stored theme before the first page is shown.
      inject(ThemeService);
      redirectWhenSessionEnds();
      // Tells about typed values that turn out not to be saved, on whatever page that is.
      inject(UnsavedToast);
    }),
  ],
};
