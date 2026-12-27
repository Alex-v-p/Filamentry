import { Component, computed, effect, inject, signal, untracked } from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { DemoData } from './demo-data';
import { LoadSteps } from './load-steps';

/** How the window ended: closed while it goes on, or done with everything told. */
type LoadEnd = 'told';

/** Loading the demo data (F23.20, F23.21 and F23.24). Closing it doesn't stop the loading. */
@Component({
  selector: 'app-load-dialog',
  imports: [Button, Icon, LoadSteps, Note, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @switch (data.phase()) {
        @case ('failed') {
          <app-note
            kind="bad"
            heading="The demo data didn’t load"
            [body]="data.problem() ?? undefined"
          />
        }
        @case ('no_answer') {
          <app-note
            kind="warn"
            icon="nolink"
            heading="No answer from the server"
            body="It may have worked. Your own things are unchanged."
          />
        }
        @case ('loaded') {
          <div class="col g12">
            <p class="st ok" role="status">
              <app-icon name="check" />

              The demo data is loaded
            </p>

            <p>Your own things stay as they were, so this is different:</p>

            <ul class="col g8">
              @for (line of differences(); track line) {
                <li>{{ line }}</li>
              }
            </ul>
          </div>
        }
        @default {
          <app-load-steps [demo]="data.demo()" />
        }
      }

      <button surfaceOther appButton (click)="surface.requestClose()">Close</button>

      @if (data.phase() === 'failed') {
        <button surfaceMain appButton kind="primary" (click)="data.load()">Try again</button>
      }

      @if (data.phase() === 'no_answer') {
        <button
          surfaceMain
          appButton
          kind="primary"
          [busy]="isChecking()"
          busyText="Checking"
          (click)="checkAgain()"
        >
          Check again
        </button>
      }
    </app-surface-frame>
  `,
})
export class LoadDialog {
  protected readonly surface = injectSurface<undefined, LoadEnd>();

  protected readonly data = inject(DemoData);

  protected readonly isChecking = signal(false);

  protected readonly differences = computed(() => this.data.demo()?.differences ?? []);

  constructor() {
    // With nothing to tell it closes by itself, and the toast says that it worked.
    effect(() => {
      if (this.data.phase() === 'loaded') {
        untracked(() => {
          if (this.differences().length === 0) {
            this.surface.close();
          }
        });
      }
    });
  }

  protected async checkAgain(): Promise<void> {
    this.isChecking.set(true);
    await this.data.checkAgain();
    this.isChecking.set(false);
  }
}

function openWindow(surfaces: Surfaces) {
  return surfaces.open<LoadDialog, undefined, LoadEnd>(LoadDialog, {
    kind: 'dialog',
    title: 'Loading the demo data',
  });
}

/** Opens the window, and starts loading unless that is going on already. */
export async function openLoadDemo(
  surfaces: Surfaces,
  toasts: Toasts,
  data: DemoData,
): Promise<void> {
  if (!data.isBusy()) {
    void data.load();
  }

  const dialog = openWindow(surfaces);

  await dialog.closed;

  // Closed once the differences were on screen: they are told.
  const wasShown = data.phase() === 'loaded' && (data.demo()?.differences.length ?? 0) > 0;

  if (wasShown || data.phase() === 'failed') {
    return;
  }

  await data.whenSettled();

  if (data.phase() === 'loaded') {
    const hasDifferences = (data.demo()?.differences.length ?? 0) > 0;

    toasts.success('Demo data loaded', {
      action: hasDifferences
        ? { label: 'See what’s different', run: () => void openWindow(surfaces) }
        : undefined,
    });
  } else if (data.phase() === 'failed') {
    toasts.error('The demo data didn’t load.', {
      action: { label: 'Try again', run: () => void openLoadDemo(surfaces, toasts, data) },
    });
  }
}
