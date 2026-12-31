import type { Route, Routes } from '@angular/router';

// Not from the index file: the route table is in the first download.
import { leavePageGuard } from '../../shared/ui/surface/leave-page';

/**
 * Lets every page ask before unsaved changes are lost, so that no destination has to think of it.
 * Routes that a destination loads lazily itself put `leavePageGuard` on their own pages.
 */
export function guardPages(routes: Routes): Routes {
  return routes.map(guardPage);
}

function guardPage(route: Route): Route {
  const children = route.children && guardPages(route.children);
  const isPage = !!(route.component || route.loadComponent);

  return {
    ...route,
    ...(children && { children }),
    ...(isPage && { canDeactivate: [...(route.canDeactivate ?? []), leavePageGuard] }),
  };
}
