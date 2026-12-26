import { inject } from '@angular/core';
import { CanActivateFn, Router, Routes } from '@angular/router';

import { PhoneForm } from '../../shared/ui/surface';

/** From 900 px there is no list: the sections are beside every page (D9, "Screens"). */
const listOnlyOnPhone: CanActivateFn = () =>
  inject(PhoneForm).isPhone() ? true : inject(Router).createUrlTree(['/settings/planning']);

/** The pages of this destination. */
export const settingsRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    canActivate: [listOnlyOnPhone],
    loadComponent: () => import('./settings-list-page').then((module) => module.SettingsListPage),
  },
  {
    path: 'planning',
    loadComponent: () => import('./planning/planning-page').then((module) => module.PlanningPage),
  },
  {
    path: 'printer',
    loadComponent: () => import('./printer/printer-page').then((module) => module.PrinterPage),
  },
  {
    path: 'general',
    loadComponent: () => import('./general/general-page').then((module) => module.GeneralPage),
  },
];
