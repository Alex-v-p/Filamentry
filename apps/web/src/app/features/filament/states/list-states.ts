/** First use, nothing in use, nothing found, couldn't load and loading (H11, H19, H20, H21). */
import { Component, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { SkeletonRows } from '../../../shared/ui/feedback';
import { ProblemBlock } from '../../../shared/ui/feedback/problem-block';
import { Icon } from '../../../shared/ui/icon/icon';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';

@Component({
  selector: 'app-first-use',
  imports: [Icon, RouterLink],
  host: { class: 'col g24' },
  template: `
    <div class="panel col g12 items-start p-6">
      <h2 class="t2">Add your first spool</h2>

      <p>
        Save it now and we’ll give it a name and a code. You can add the material, colour and
        weight later.
      </p>

      <a
        class="btn pri min-h-11"
        [routerLink]="isOffline() ? null : links.addSpool"
        [attr.tabindex]="isOffline() ? 0 : null"
        [attr.aria-disabled]="isOffline() || null"
      >
        <app-icon name="plus" />
        Add spool
      </a>
      @if (isOffline()) {
        <p class="s m">Reconnect to add a spool.</p>
      }
    </div>

    <div class="col g4">
      <h2 class="t3">What you get</h2>

      <p class="s m">
        Plans that check if each plate fits on one spool, and a warning before you run short. Slots
        appear here once you have a spool to load.
      </p>
    </div>
  `,
})
export class FirstUse {
  readonly isOffline = input(false);

  protected readonly links = filamentLinks;
}

/** Every spool is used up: the slots and buttons stay, and this stands where the list was. */
@Component({
  selector: 'app-none-in-use',
  imports: [RouterLink],
  host: { class: 'panel col g12 items-start p-6' },
  template: `
    <p class="b">No spools in use</p>

    <a
      class="btn"
      [routerLink]="isOffline() ? null : links.addSpool"
      [attr.tabindex]="isOffline() ? 0 : null"
      [attr.aria-disabled]="isOffline() || null"
    >
      Add spool
    </a>
  `,
})
export class NoneInUse {
  readonly isOffline = input(false);

  protected readonly links = filamentLinks;
}

@Component({
  selector: 'app-no-match',
  imports: [MovesFocusOn],
  host: { class: 'panel col g12 items-start p-6' },
  template: `
    <p class="b">No spools match</p>

    <button type="button" class="btn" appMovesFocusOn (click)="cleared.emit()">Clear all</button>
  `,
})
export class NoMatch {
  readonly cleared = output<void>();
}

@Component({
  selector: 'app-spools-load-failed',
  imports: [Icon, MovesFocusOn, ProblemBlock, RouterLink],
  host: { class: 'block' },
  template: `
    <div class="panel p-6">
      <app-problem-block
        role="alert"
        icon="warn"
        heading="Your spools didn’t load"
        text="The app works, but its database doesn’t answer. Nothing is lost, your weights are safe. If this stays, check that the database container is running."
      >
        <button type="button" class="btn pri" appMovesFocusOn (click)="retry.emit()">
          <app-icon name="reset" />
          Try again
        </button>

        <a class="btn quiet" [routerLink]="links.systemHealth">Open system health</a>
      </app-problem-block>
    </div>
  `,
})
export class SpoolsLoadFailed {
  readonly retry = output<void>();

  protected readonly links = filamentLinks;
}

@Component({
  selector: 'app-filament-skeleton',
  imports: [SkeletonRows],
  host: { class: 'col g32' },
  template: `
    <p class="sr">Loading your spools</p>

    <div class="col g16">
      <h2 class="t2">In the printer</h2>

      <div class="grid grid-cols-2 gap-4 min-[900px]:grid-cols-4" aria-hidden="true">
        @for (slot of [1, 2, 3, 4]; track slot) {
          <div class="panel col g8 p-4">
            <span class="s m">Slot {{ slot }}</span>
            <span class="skel block h-24"></span>
          </div>
        }
      </div>
    </div>

    <div class="col g16">
      <h2 class="t2">All spools</h2>

      <app-skeleton-rows />
    </div>
  `,
})
export class FilamentSkeleton {}
