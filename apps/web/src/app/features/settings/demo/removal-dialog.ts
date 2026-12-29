import { Component, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { TrackedSave } from '../../../core/saves/tracked-save';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadState, Note } from '../../../shared/ui/feedback';
import { SubmitFeedback, SubmitSummary } from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { Demo, DemoData } from './demo-data';
import { openLoadDemo } from './load-dialog';
import { addedLines, goesAway, printerLine, stays } from './removal-words';

/** What to do once it is gone, also when that is only known after the window was closed. */
type RemovalDone = (demo: Demo | null) => void;

/**
 * Removing the demo data (F23.13 to F23.16 and F23.22). It always shows the list of the server
 * first, and sends back which list that was: nothing goes that wasn't shown.
 */
@Component({
  selector: 'app-removal-dialog',
  imports: [
    Button,
    LoadContent,
    LoadState,
    Note,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame>
      <app-load-state
        variant="part"
        [resource]="removal"
        failedTitle="What would go didn’t load"
        safeText="Nothing was removed."
        what="Looking at what would go"
      >
        <ng-template appLoadContent>
          <div class="col g16">
            @if (hasNoAnswer()) {
              <app-note
                kind="warn"
                icon="nolink"
                heading="No answer from the server"
                body="The demo data may be removed already. Your own things stay either way."
              />
            } @else if (isNewList()) {
              <app-note
                kind="warn"
                heading="Something of yours changed meanwhile"
                body="Nothing was removed. This is the list of now."
              />
            }

            @if (asksAboutOwn()) {
              <p>You added something to the samples. It goes away with them:</p>

              <ul class="col g8">
                @for (line of ownLines(); track line) {
                  <li class="b">{{ line }}</li>
                }
              </ul>

              <p class="s m">Everything else that is yours stays.</p>
            } @else if (removal.data(); as list) {
              <dl class="kv">
                <dt>Goes away</dt>
                <dd>{{ goesAway(list) }}</dd>

                <dt>Stays</dt>
                <dd>{{ stays(list) }}</dd>

                <dt>Printer</dt>
                <dd>{{ printerLine(list.printer) }}</dd>
              </dl>

              <p class="s m">This can’t be undone. You can load the demo data again later.</p>
            }
          </div>
        </ng-template>
      </app-load-state>

      <button surfaceOther appButton (click)="surface.requestClose()">
        {{ hasNoAnswer() ? 'Close' : 'Keep the demo' }}
      </button>

      <app-submit-summary surfaceNote [feedback]="feedback" />

      @if (asksAboutOwn()) {
        <button surfaceMain appButton kind="primary" (click)="hasAgreed.set(true)">Continue</button>
      } @else if (removal.data() && !hasNoAnswer()) {
        <button
          surfaceMain
          appButton
          kind="danger"
          [busy]="isRemoving()"
          busyText="Removing"
          class="min-h-11"
          (click)="feedback.submit()"
        >
          Remove demo data
        </button>
      }
    </app-surface-frame>
  `,
})
export class RemovalDialog {
  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  protected readonly surface = injectSurface<RemovalDone>();

  private readonly connection = inject(Connection);

  protected readonly removal = createResource({
    params: () => 'demo-removal',
    load: () => this.api.get('/api/v1/demo/removal'),
  });

  /** "Continue" was pressed about the things of the owner that go along. */
  protected readonly hasAgreed = signal(false);

  protected readonly isRemoving = signal(false);

  protected readonly hasNoAnswer = signal(false);

  protected readonly isNewList = signal(false);

  protected readonly ownLines = computed(() => addedLines(this.removal.data()?.added ?? []));

  protected readonly asksAboutOwn = computed(
    () => this.ownLines().length > 0 && !this.hasAgreed() && !this.hasNoAnswer(),
  );

  protected readonly goesAway = goesAway;

  protected readonly stays = stays;

  protected readonly printerLine = printerLine;

  private save: TrackedSave<Demo> | null = null;

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      if (this.connection.isOffline()) {
        return [{ message: 'No connection. Reconnect to remove the demo data.' }];
      }
      if (this.removal.busy() || !this.removal.data()) {
        return [{ message: 'Wait for the list of what will be removed.' }];
      }
      return [];
    },
    noAnswer: this.hasNoAnswer,
    checkAgain: async () => {
      if (this.save) {
        await this.pending.lookUp(this.save);
      }
    },
    submit: () => this.remove(),
  });

  private async remove(): Promise<void> {
    const list = this.removal.data();

    if (!list || this.save) {
      return;
    }

    this.isNewList.set(false);
    this.isRemoving.set(true);

    const save = this.pending.start<Demo>({
      send: (idempotencyKey) =>
        this.api.post('/api/v1/demo/removal', { body: { seen: list.seen }, idempotencyKey }),
    });

    this.save = save;
    this.surface.setSaving(true);

    const end = await save.send();
    this.surface.setSaving(false);

    if (end) {
      this.finishAttempt(end);
    } else if (!save.isForgotten) {
      this.hasNoAnswer.set(true);
      void save.ended.then((outcome) => {
        this.finishAttempt(outcome);
        if (this.surface.isOpen() && !this.feedback.busy()) {
          this.feedback.present(false);
        }
      });
    }
  }

  private finishAttempt(end: Awaited<TrackedSave<Demo>['ended']>): void {
    this.save = null;
    this.isRemoving.set(false);
    this.hasNoAnswer.set(false);

    if (end.kind === 'done') {
      this.finish(end.saved ?? null);
    } else if (end.kind === 'refused' && end.problem.code === 'demo_changed') {
      this.hasAgreed.set(false);
      this.isNewList.set(true);
      this.removal.reload();
    } else if (end.kind === 'refused' && end.problem.code === 'demo_not_loaded') {
      // Removed on another device.
      this.finish(null);
    } else if (end.kind === 'refused' || end.kind === 'closed') {
      this.feedback.refuse(end.problem);
    }
  }

  private finish(demo: Demo | null): void {
    this.surface.close();
    this.surface.data(demo);
  }

}

/** Afterwards the owner is in his library, or at its first page when that is empty (F23.17). */
export function openRemoveDemo(services: {
  surfaces: Surfaces;
  toasts: Toasts;
  data: DemoData;
  router: Router;
}): void {
  const { surfaces, toasts, data, router } = services;

  const whenRemoved: RemovalDone = (demo) => {
    data.removed(demo);
    void data.read();
    void router.navigateByUrl('/');
    toasts.success('Demo data removed', {
      action: { label: 'Load it again', run: () => void openLoadDemo(surfaces, toasts, data) },
    });
  };

  surfaces.open<RemovalDialog, RemovalDone>(RemovalDialog, {
    kind: 'dialog',
    title: 'Remove the demo data?',
    ignoreOutsideClick: true,
    data: whenRemoved,
  });
}
