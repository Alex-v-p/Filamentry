import { Router } from '@angular/router';

/**
 * For "Open again" of a dialog: goes to the page it belongs to, then opens it. Nothing opens when
 * the owner chose to stay where something else is typed.
 */
export async function openOnPage(router: Router, address: string, open: () => void): Promise<void> {
  const isThere = () => pathOf(router.url) === pathOf(address);

  if (!isThere()) {
    await router.navigateByUrl(address);
  }

  if (isThere()) {
    open();
  }
}

function pathOf(address: string): string {
  return address.split(/[?#]/)[0];
}
