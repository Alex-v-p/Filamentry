import { Component } from '@angular/core';

import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOpener,
  SurfaceOther,
  injectSurface,
} from '../../shared/ui/surface';

/** Asked instead of "Leave without saving?" when signing out would lose something (G61.15). */
@Component({
  selector: 'app-sign-out-question',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <p>If you sign out now, the changes on this page are lost.</p>

      <button surfaceOther type="button" class="btn" (click)="surface.close(true)">
        Sign out anyway
      </button>

      <button
        surfaceMain
        type="button"
        class="btn pri"
        data-surface-focus
        (click)="surface.requestClose()"
      >
        Stay here
      </button>
    </app-surface-frame>
  `,
})
class SignOutQuestion {
  protected readonly surface = injectSurface<undefined, true>();
}

/** True when the owner signs out anyway. */
export async function askToSignOut(surfaces: SurfaceOpener): Promise<boolean> {
  const dialog = surfaces.open<SignOutQuestion, undefined, true>(SignOutQuestion, {
    kind: 'dialog',
    title: 'You have unsaved changes',
    ignoreOutsideClick: true,
  });

  return (await dialog.closed) === true;
}
