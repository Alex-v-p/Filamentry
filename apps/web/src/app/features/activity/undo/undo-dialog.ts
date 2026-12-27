/** The window of an undo: the effect first, then what came of it (boards F12.1 to F12.19). */
import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  signal,
} from '@angular/core';
import { Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { localDay } from '../../../core/format/instant';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd } from '../../../core/saves/tracked-save';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceOpener,
  SurfaceRef,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import type { Entry, UndoPreview, UndoneEntry } from '../data/activity-types';
import { previewRows } from '../data/preview-rows';
import { Refusal, refusalOf, stillText, undoneText, windowWords } from '../data/undo-words';
import { Reason } from '../list/reason';
import { Sentence } from '../list/sentence';
import { ActivityUndo, UndoSave } from './activity-undo';

export interface UndoDialogData {
  entry: Entry;

  /** Shows and focuses an entry on the page, for "Open entry". */
  openEntry: (eventId: string) => void;

  /** The server said no, so the list shows an older state. */
  refused: () => void;
}

type View = 'loading' | 'preview' | 'unanswered' | 'not-undone' | 'refused' | 'failed';

@Component({
  selector: 'app-undo-dialog',
  imports: [Button, Icon, Reason, Sentence, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [heading]="heading()">
      @switch (view()) {
        @case ('loading') {
          <p class="s m" role="status">Loading</p>
        }

        @case ('preview') {
          <p><app-sentence [parts]="entry.sentence" /></p>

          <dl class="col g8">
            @for (row of rows(); track $index) {
              <div class="row g16 top">
                @if (row.label) {
                  <dt class="m w-32 flex-none">{{ row.label }}</dt>
                }

                <dd class="wrap-anywhere">{{ row.value }}</dd>
              </div>
            }
          </dl>

          <p class="s m">{{ words().note }}</p>
        }

        @case ('unanswered') {
          <div class="note warn" role="alert">
            <app-icon name="nolink" />

            <div class="grow">
              <p class="b">No answer from the server</p>

              <p class="s">
                It may have worked. Filamentry looks up whether it did as soon as the server
                answers.
              </p>
            </div>
          </div>
        }

        @case ('not-undone') {
          <div class="note bad" role="alert">
            <app-icon name="x" />

            <div class="grow">
              <p class="b">It wasn’t undone</p>

              <p class="s">{{ still() }}</p>
            </div>
          </div>
        }

        @case ('refused') {
          @if (refusal(); as refusal) {
            @if (newer(); as newer) {
              <p><app-sentence [parts]="newer.sentence" /></p>

              <p class="s m"><app-sentence [parts]="newer.detail" /></p>
            }

            <p><app-reason [reason]="refusal.reason" (openEntry)="leaveForEntry($event)" /></p>

            @if (refusal.now) {
              <p class="s m">{{ refusal.now }}</p>
            }
          }
        }

        @case ('failed') {
          <p role="alert">{{ failure() }}</p>
        }
      }

      <button
        appButton
        surfaceOther
        data-surface-focus
        [unavailable]="surface.saving()"
        (click)="surface.requestClose()"
      >
        {{ view() === 'preview' || view() === 'not-undone' ? words().keep : 'Close' }}
      </button>

      <!-- One element for all of them, because the frame takes only one main button. -->
      <span surfaceMain class="contents">
        @switch (view()) {
          @case ('preview') {
            <button
              appButton
              kind="primary"
              busyText="Undoing"
              [saving]="surface.saving()"
              (click)="undo()"
            >
              {{ words().confirm }}
            </button>
          }

          @case ('not-undone') {
            <button appButton kind="primary" busyText="Undoing" (click)="undo()">Try again</button>
          }

          @case ('unanswered') {
            <button
              appButton
              kind="primary"
              data-check-again
              [saving]="checking()"
              [busyText]="null"
              (click)="checkAgain()"
            >
              <app-icon name="reset" />
              Check again
            </button>
          }

          @case ('failed') {
            <button appButton kind="primary" (click)="loadPreview()">Try again</button>
          }

          @case ('refused') {
            @if (refusal()?.open; as open) {
              <button appButton kind="primary" (click)="leaveFor(open.page)">
                {{ open.words }}
              </button>
            }
          }
        }
      </span>
    </app-surface-frame>
  `,
})
export class UndoDialog {
  protected readonly surface = injectSurface<UndoDialogData, void>();

  protected readonly entry = this.surface.data.entry;

  protected readonly view = signal<View>('loading');

  protected readonly checking = signal(false);

  protected readonly failure = signal('');

  protected readonly refusal = signal<Refusal | null>(null);

  protected readonly newer = signal<Entry | null>(null);

  private readonly preview = signal<UndoPreview | null>(null);

  protected readonly words = computed(() => windowWords(this.entry, this.preview()));

  protected readonly rows = computed(() => {
    const preview = this.preview();

    return preview ? previewRows(this.entry, preview) : [];
  });

  protected readonly still = computed(() => stillText(this.entry, this.preview()));

  protected readonly heading = computed(() =>
    this.view() === 'refused' ? (this.refusal()?.title ?? null) : this.words().title,
  );

  private readonly undos = inject(ActivityUndo);

  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly toasts = inject(Toasts);

  private readonly router = inject(Router);

  private readonly injector = inject(Injector);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  constructor() {
    const waiting = this.undos.waitingFor(this.entry.id);

    if (waiting) {
      this.view.set('unanswered');
      void waiting.ended.then((end) => this.settle(end));
    } else {
      void this.loadPreview();
    }
  }

  protected async loadPreview(): Promise<void> {
    this.view.set('loading');

    try {
      this.preview.set(await firstValueFrom(withAnswerLimit(this.undos.preview(this.entry.id))));
      this.view.set('preview');
    } catch (error) {
      this.showProblem(ApiProblem.from(error));
    }
  }

  protected async undo(): Promise<void> {
    if (this.surface.saving()) {
      return;
    }

    const save: UndoSave = this.undos.start(this.entry.id);

    void save.ended.then((end) => this.settle(end));

    this.view.set('preview');
    this.surface.setSaving(true);

    const end = await save.send();

    this.surface.setSaving(false);

    if (!end) {
      this.view.set('unanswered');
      this.focusAfterRender('[data-check-again]');
    }
  }

  protected async checkAgain(): Promise<void> {
    const save = this.undos.waitingFor(this.entry.id);

    if (!save || this.checking()) {
      return;
    }

    this.checking.set(true);
    await this.pending.lookUp(save);
    this.checking.set(false);
  }

  protected async leaveFor(page: string): Promise<void> {
    this.surface.close();
    await this.surface.closed;
    await this.router.navigateByUrl(page);
  }

  protected async leaveForEntry(eventId: string): Promise<void> {
    this.surface.close();
    await this.surface.closed;
    this.surface.data.openEntry(eventId);
  }

  /** The result is known, at once or by a look-up; the window may be closed by now. */
  private settle(end: SaveEnd<UndoneEntry | null>): void {
    if (end.kind === 'done' || end.kind === 'removed') {
      const added = end.kind === 'done' ? end.saved?.event_id : null;

      this.surface.close();
      this.toasts.success(undoneText(this.entry, this.preview()), {
        action: added
          ? { label: 'Open entry', run: () => this.surface.data.openEntry(added) }
          : undefined,
      });

      return;
    }

    const isNeverSeen = end.kind === 'closed';

    if (!this.surface.isOpen()) {
      const reason = isNeverSeen ? 'It wasn’t undone.' : end.problem.detail;

      if (end.problem.status === 409) {
        this.surface.data.refused();
      }

      this.toasts.error(`Couldn’t undo this. ${reason}`);

      return;
    }

    if (isNeverSeen) {
      this.view.set('not-undone');
    } else {
      this.showProblem(end.problem);
    }

    this.focusAfterRender('[data-surface-focus]');
  }

  private showProblem(problem: ApiProblem): void {
    if (problem.status !== 409) {
      this.failure.set(problem.detail);
      this.view.set('failed');
      return;
    }

    const refusal = refusalOf(this.entry, problem, localDay(new Date().toISOString())!);

    this.surface.data.refused();
    this.refusal.set(refusal);
    this.view.set('refused');

    if (refusal.newerEventId) {
      void this.loadNewer(refusal.newerEventId);
    }
  }

  private async loadNewer(eventId: string): Promise<void> {
    const found = await firstValueFrom(
      this.api.get('/api/v1/activity/{event_id}', { path: { event_id: eventId } }),
    ).catch(() => null);

    this.newer.set(found?.event ?? null);
  }

  /** The button that had the focus has made way for another one. */
  private focusAfterRender(selector: string): void {
    afterNextRender(() => this.element.querySelector<HTMLElement>(selector)?.focus(), {
      injector: this.injector,
    });
  }
}

export function openUndoDialog(
  surfaces: SurfaceOpener,
  origin: HTMLElement,
  data: UndoDialogData,
): SurfaceRef<void> {
  return surfaces.open<UndoDialog, UndoDialogData, void>(UndoDialog, {
    kind: 'dialog',
    title: 'Undo this change?',
    origin,
    data,
  });
}
