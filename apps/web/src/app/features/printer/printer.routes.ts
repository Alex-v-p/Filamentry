import { Routes } from '@angular/router';

import type { PageInfo } from '../../core/shell/page-info';
import { leavePageGuard } from '../../shared/ui/surface/leave-page';

/** A page below the Printer page. */
function inside(title: string, up: string): { page: PageInfo } {
  return { page: { title, kind: 'inside', destination: 'printer', up } };
}

/**
 * The pages of this destination. Confirm, log and change show the result form over the page they
 * came from (D6, "Screens"); the pages here decide that.
 */
export const printerRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    data: {
      page: {
        title: 'Printer',
        kind: 'main',
        destination: 'printer',
        hideBarTitle: true,
      } satisfies PageInfo,
    },
    loadComponent: () => import('./live/printer-page').then((module) => module.PrinterPage),
  },
  {
    path: 'connection',
    data: inside('Connection details', '/printer'),
    loadComponent: () =>
      import('./connection/connection-page').then((module) => module.ConnectionPage),
  },
  {
    path: 'confirm',
    data: inside('Prints to confirm', '/printer'),
    loadComponent: () => import('./confirm/confirm-page').then((module) => module.ConfirmPage),
  },
  {
    path: 'confirm/:printId',
    data: inside('Prints to confirm', '/printer'),
    loadComponent: () => import('./confirm/confirm-page').then((module) => module.ConfirmPage),
  },
  {
    path: 'log',
    data: inside('Log a print', '/printer'),
    loadComponent: () => import('./log/log-page').then((module) => module.LogPage),
  },
  {
    path: 'prints',
    data: inside('All prints', '/printer'),
    loadComponent: () => import('./prints/prints-page').then((module) => module.PrintsPage),
  },
  {
    path: 'prints/:id',
    data: inside('Print', '/printer/prints'),
    loadComponent: () => import('./prints/print-page').then((module) => module.PrintPage),
  },
  {
    path: 'prints/:id/model',
    data: inside('Which model is this?', '/printer/prints'),
    canDeactivate: [leavePageGuard],
    loadComponent: () =>
      import('./link/choose-model-page').then((module) => module.ChooseModelPage),
  },
  {
    path: 'prints/:id/change',
    data: inside('Print', '/printer/prints'),
    loadComponent: () => import('./prints/print-page').then((module) => module.PrintPage),
  },
];
