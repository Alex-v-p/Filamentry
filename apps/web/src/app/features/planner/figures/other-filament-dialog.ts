/**
 * Another colour or material than the plate was sliced for (boards K27.27 to K27.29): the owner's
 * OK, for this planned print only, with figures for that filament. The old figures are only shown.
 * Another colour takes typed figures; another material needs a file that was sliced for it.
 */
import { Component, computed, inject, signal, viewChild } from '@angular/core';
import { RouterLink } from '@angular/router';
import { switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import { SubmitFeedback, SubmitFeedbackDirective, SubmitSummary } from '../../../shared/ui/forms';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import type { PlateView } from '../data/page-types';
import { addFileFor } from '../data/planner-links';
import { createDialogSave } from '../marks/dialog-save';
import { plateName } from '../plates/plate-row';
import { FigureFields } from './figure-fields';
import {
  currentFor,
  filamentName,
  figuresText,
  readFigures,
  sendFigures,
  type FigureLine,
  type FigureSet,
} from './plate-figures';

export interface OtherFilamentData {
  plate: PlateView;
  /** Every colour of the plate, with the new filament filled in. */
  lines: readonly FigureLine[];
  /** The line that changes, and what it was. */
  channel: number;
  before: string;
  isOtherMaterial: boolean;
  /**
   * Called with the owner's OK. When the dialog closes without it, nothing was agreed; `away`: the
   * owner went to add a file.
   */
  agreed: (estimateId: string) => void;
}

@Component({
  selector: 'app-planner-other-filament-dialog',
  imports: [
    Button,
    FigureFields,
    SubmitFeedbackDirective,
    SubmitSummary,
    RouterLink,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame
      [appSubmitFeedback]="feedback"
      [problem]="save.problem()"
      [unsaved]="fields()?.isChanged() ? 'You haven’t saved these figures.' : null"
    >
      <p>{{ name }}</p>

      @if (sets.data()) {
        <p>
          It was sliced for {{ data.before }}. Your OK for {{ wanted }} counts for this print only.
        </p>

        @if (current(); as found) {
          <p>For {{ wanted }}: {{ text(found) }}.</p>
        } @else if (data.isOtherMaterial) {
          <p>
            Another material prints differently, so typed figures aren’t enough. Slice the plate for
            {{ wanted }}, add that file, then choose this spool again.
          </p>
        } @else if (isAgreed()) {
          <p class="s m">
            @if (own(); as old) {
              For {{ data.before }} it was {{ text(old) }}.
              @if (old.verdict.state === 'current') {
                <button type="button" class="btn" (click)="estimate(old)">
                  Use these figures as an estimate
                </button>
              }
            }
            Enter the figures for {{ wanted }}.
          </p>

          <app-planner-figure-fields [lines]="data.lines" />

          @if (fileLink; as link) {
            <a
              class="link"
              [routerLink]="link.path"
              [queryParams]="link.query"
              (click)="surface.close('away')"
            >
              Add a sliced file instead
            </a>
          }
        } @else {
          <p>Enter grams or print time, or use the current figures as an estimate.</p>
        }
      } @else if (sets.status() === 'failed') {
        <p role="alert">The figures didn’t load.</p>
      } @else {
        <p class="m" role="status">Loading the figures</p>
      }

      <button appButton surfaceOther (click)="surface.requestClose()">
        Keep {{ data.before }}
      </button>

      <app-submit-summary surfaceNote [feedback]="feedback" />

      <span surfaceMain class="contents">
        @if (sets.status() === 'failed') {
          <button appButton (click)="sets.reload()">Try again</button>
        } @else if (current(); as found) {
          <button appButton kind="primary" (click)="agree(found)">Use {{ wanted }}</button>
        } @else if (sets.data() && data.isOtherMaterial) {
          @if (fileLink; as link) {
            <a
              class="btn pri"
              [routerLink]="link.path"
              [queryParams]="link.query"
              (click)="surface.close('away')"
            >
              Add a sliced file
            </a>
          }
        } @else if (sets.data() && !isAgreed()) {
          <button appButton kind="primary" (click)="isAgreed.set(true)">Use {{ wanted }}</button>
        } @else if (sets.data() && !save.unanswered()) {
          <button appButton kind="primary" [saving]="surface.saving()" (click)="feedback.submit()">
            Compare plans
          </button>
        }
      </span>
    </app-surface-frame>
  `,
})
export class OtherFilamentDialog {
  protected readonly surface = injectSurface<OtherFilamentData, 'away'>();

  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  protected readonly data = this.surface.data;

  protected readonly name = plateName(this.data.plate);

  protected readonly wanted = filamentName(
    this.data.lines.find((line) => line.channel === this.data.channel)!,
  );

  protected readonly fileLink = addFileFor(this.data.plate);

  protected readonly save = createDialogSave();

  protected readonly fields = viewChild(FigureFields);

  protected readonly feedback = new SubmitFeedback({
    validate: () => this.fields()?.issues() ?? [{ message: 'Wait for the plate to load.' }],
    submit: () => this.submit(),
    noAnswer: this.save.unanswered,
    checkAgain: this.save.checkAgain,
  });

  protected readonly isAgreed = signal(false);

  protected readonly sets = createResource({
    params: () => this.data.plate.plate_id,
    load: (plateId) => readFigures(this.api, plateId),
  });

  /** Figures for this filament from an earlier time: nothing is typed twice. */
  protected readonly current = computed(() => {
    const found = currentFor(this.sets.data() ?? [], this.data.lines);

    return found && this.data.isOtherMaterial && found.summary.origin === 'typed' ? null : found;
  });

  protected readonly own = computed(
    () => this.sets.data()?.find((set) => set.summary.for_filaments === null) ?? null,
  );

  protected readonly text = figuresText;

  protected estimate(old: FigureSet): void {
    this.fields()?.useEstimate(
      this.data.lines.map(
        (line) =>
          old.channels.find((one) => one.channel === line.channel)?.grams ??
          (this.data.lines.length === 1 ? old.total_grams : null),
      ),
      old.duration_s,
    );
  }
  protected agree(found: FigureSet): void {
    this.data.agreed(found.summary.estimate_id);
    this.surface.close();
  }

  protected submit(): void {
    const typed = this.fields()?.read();

    if (!typed) {
      return;
    }

    const { plate, lines, agreed } = this.data;
    const stored = () => readFigures(this.api, plate.plate_id);

    void this.save.run<FigureSet[]>({
      refused: 'Nothing was saved',
      refusedLater: 'The figures aren’t saved.',
      send: (idempotencyKey) =>
        sendFigures(this.api, plate.plate_id, lines, typed, {
          isOther: true,
          idempotencyKey,
        }).pipe(switchMap(stored)),
      readSaved: stored,
      done: (sets) => {
        const found = currentFor(sets ?? [], lines);

        if (found) {
          agreed(found.summary.estimate_id);
        } else {
          this.toasts.error(
            'The figures are saved, but the plate changed. Choose the spool again.',
          );
        }
      },
    });
  }
}
