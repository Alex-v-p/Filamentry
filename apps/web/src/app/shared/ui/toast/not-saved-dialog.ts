import { Component, effect, inject } from '@angular/core';

import { PendingSaves, UnsavedThing } from '../../../core/saves/pending-saves';
import { Button } from '../button/button';
import { capitalised, joinNouns } from '../forms/form/merge';
import { injectSurface } from '../surface/open-surface';
import { SurfaceFrame, SurfaceMain, SurfaceOther } from '../surface/surface-frame';
import { untilRouterAnswered } from '../surface/surface-history';
import { SurfaceOpener } from '../surface/surface-types';

/** "Black E isn’t saved.", "Black E and the weight of Black B aren’t saved." */
export function notSavedSentence(things: readonly UnsavedThing[]): string {
  const names = capitalised(joinNouns(things.map(({ name }) => name)));

  return `${names} ${things.length === 1 ? 'isn’t' : 'aren’t'} saved.`;
}

type OpenAgain = (thing: UnsavedThing) => void;

/** Everything that was typed and isn't saved (P8.14). */
@Component({
  selector: 'app-not-saved-list',
  imports: [Button, SurfaceFrame, SurfaceOther],
  template: `
    <app-surface-frame>
      <ul class="flex flex-col">
        @for (thing of pending.unsaved(); track thing.id) {
          <li
            class="flex items-center justify-between gap-3 border-t border-line py-3 first:border-t-0 first:pt-0 last:pb-0"
          >
            <span class="min-w-0">
              <span class="b block wrap-anywhere">{{ thing.title }}</span>
              <span class="s m block wrap-anywhere">{{ thing.about }}</span>
            </span>

            <button
              appButton
              small
              class="flex-none"
              [attr.aria-label]="'Open again: ' + thing.about + ', ' + thing.title"
              (click)="reopen(thing)"
            >
              Open again
            </button>
          </li>
        }
      </ul>

      <button appButton surfaceOther (click)="surface.requestClose()">Close</button>
    </app-surface-frame>
  `,
})
class NotSavedList {
  protected readonly surface = injectSurface<OpenAgain, void>();

  protected readonly pending = inject(PendingSaves);

  constructor() {
    effect(() => {
      if (this.pending.unsaved().length === 0) {
        this.surface.close();
      }
    });
  }

  protected async reopen(thing: UnsavedThing): Promise<void> {
    this.surface.close();
    await this.surface.closed;
    // On a phone the dialog has just taken back its step in the history. The router still answers
    // that, and would cancel a form that opens by going to its page.
    await untilRouterAnswered();
    this.surface.data(thing);
  }
}

/** The question of P19, about everything that would be lost. */
@Component({
  selector: 'app-discard-unsaved',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <p class="wrap-anywhere">{{ surface.data }}</p>

      <button appButton surfaceOther (click)="surface.close(true)">Discard changes</button>

      <button
        appButton
        surfaceMain
        kind="primary"
        data-surface-focus
        (click)="surface.requestClose()"
      >
        Keep editing
      </button>
    </app-surface-frame>
  `,
})
class DiscardUnsaved {
  protected readonly surface = injectSurface<string, true>();
}

export function openNotSavedList(surfaces: SurfaceOpener, openAgain: OpenAgain): void {
  surfaces.open<NotSavedList, OpenAgain>(NotSavedList, {
    kind: 'dialog',
    title: 'Not saved',
    data: openAgain,
  });
}

/** True when the owner lets all of it go. */
export async function askToDiscard(
  surfaces: SurfaceOpener,
  things: readonly UnsavedThing[],
): Promise<boolean> {
  const dialog = surfaces.open<DiscardUnsaved, string, true>(DiscardUnsaved, {
    kind: 'dialog',
    title: 'Leave without saving?',
    data: notSavedSentence(things),
    ignoreOutsideClick: true,
  });

  return (await dialog.closed) === true;
}
