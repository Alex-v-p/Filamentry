import { Component, effect, inject, untracked } from '@angular/core';
import { Router, RouterOutlet } from '@angular/router';

import { signInUrl } from '../../core/auth/guards';
import { PageHold } from '../../core/auth/page-hold';
import { SessionStore } from '../../core/auth/session-store';
import { NavigationMemory } from '../../core/shell/navigation-memory';

/**
 * Around the pattern pages, which lie outside the shell: a page opened from another one starts at
 * the top, and Back and Forward return to the old place, as inside the app.
 *
 * They can also be read without signing in, so the app doesn't leave them when a session ends. After
 * a sign-out, typed text would stay on screen: a page that was open signed in is left here.
 *
 * The examples of a save without an answer need a signed-in tab: signed out, nothing is looked up
 * and no "isn't saved" toast shows.
 */
@Component({
  selector: 'app-patterns-frame',
  imports: [RouterOutlet],
  template: `<router-outlet />`,
})
export class PatternsFrame {
  constructor() {
    inject(NavigationMemory).start();
    leaveAfterSignOut();

    // No guard reads the session here, and a tab opened by its address must still know that it is
    // signed in to notice a later sign-out.
    void inject(SessionStore).ensureLoaded();
  }
}

/** As `redirectWhenSessionEnds` does for the signed-in pages; a held page stays for its dialog. */
function leaveAfterSignOut(): void {
  const session = inject(SessionStore);
  const router = inject(Router);
  const hold = inject(PageHold);
  let wasSignedIn = false;

  effect(() => {
    const state = session.state();

    untracked(() => {
      if (wasSignedIn && state === 'signed_out' && !hold.isHeld()) {
        void router.navigateByUrl(signInUrl(router, router.url));
      }

      wasSignedIn = state === 'signed_in';
    });
  });
}
