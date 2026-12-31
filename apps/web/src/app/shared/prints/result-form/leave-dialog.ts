/**
 * D0's leave question, for "Merge them": it ends the form without going anywhere, so the shared
 * question, which closes a drawer on "Discard changes", can't ask it.
 */
import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceMain, SurfaceOther, Surfaces, injectSurface } from '../../ui/surface';

interface LeaveData {
  /** What would be lost. */
  sentence: string;
  discard: string;
}

@Component({
  selector: 'app-result-leave-dialog',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <p>{{ surface.data.sentence }}</p>

      <button surfaceOther type="button" class="btn" (click)="surface.close(true)">
        {{ surface.data.discard }}
      </button>

      <button
        surfaceMain
        type="button"
        class="btn pri"
        data-surface-focus
        (click)="surface.requestClose()"
      >
        Keep editing
      </button>
    </app-surface-frame>
  `,
})
class LeaveDialog {
  protected readonly surface = injectSurface<LeaveData, boolean>();
}

/** True when the owner lets the changes go. */
export async function confirmDiscarding(
  surfaces: Surfaces,
  sentence: string,
  origin: HTMLElement,
  title = 'Leave without saving?',
  discard = 'Discard changes',
): Promise<boolean> {
  const dialog = surfaces.open<LeaveDialog, LeaveData, boolean>(LeaveDialog, {
    kind: 'dialog',
    title,
    data: { sentence, discard },
    origin,
    ignoreOutsideClick: true,
    // The form under it stays as it is.
    keepsBelow: true,
  });

  return (await dialog.closed) === true;
}
