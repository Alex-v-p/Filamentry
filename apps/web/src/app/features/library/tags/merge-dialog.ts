/** "Merge": choose what takes the old one's place (boards G54.4, G54.10, G54.12). */
import { Component, computed } from '@angular/core';
import { FormField, required } from '@angular/forms/signals';
import { Observable, of } from 'rxjs';

import { Button } from '../../../shared/ui/button/button';
import {
  EditFormDirective,
  SelectField,
  SubmitFieldDirective,
  SubmitSummary,
  createEditForm,
} from '../../../shared/ui/forms';
import {
  PickOption,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import type { Change } from './library-changes';

export interface MergeDialogData {
  /** Unique per thing that is merged. */
  id: string;

  /** "Merge “two halves” into" */
  label: string;

  /** "Choose a tag." */
  missing: string;

  /** The others, most used first, then A to Z. */
  options: readonly PickOption<string>[];

  /** What happens, once a target is chosen. */
  consequence: (intoName: string) => string;

  send: (intoId: string, idempotencyKey: string) => Observable<Change>;

  saved: (change: Change) => void;

  reopen: () => void;
}

@Component({
  selector: 'app-merge-dialog',
  imports: [
    Button,
    EditFormDirective,
    FormField,
    SelectField,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g12" #editor="appEditForm" [appEditForm]="form">
        <app-select-field
          appSubmitField="into"
          [label]="data.label"
          [formField]="form.fields.into"
          [options]="data.options"
          failedText="The list didn’t load"
        />

        @if (consequence(); as text) {
          <p class="s m">{{ text }}</p>
        }

      </form>

      <app-submit-summary surfaceNote [feedback]="editor.submission" />

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        {{ form.noAnswer() ? 'Close' : 'Cancel' }}
      </button>

      <button
        surfaceMain
        appButton
        kind="primary"
        busyText="Saving"
        [saving]="form.saving()"
        (click)="editor.save()"
      >
        Merge
      </button>
    </app-surface-frame>
  `,
})
export class MergeDialog {
  protected readonly surface = injectSurface<MergeDialogData>();

  protected readonly data = this.surface.data;

  protected readonly form = createEditForm<{ into: string | null }, Change>({
    id: this.data.id,
    record: { values: { into: null }, version: null },
    fields: { into: { label: this.data.label, noun: 'the choice' } },
    rules: (path) => required(path.into, { message: this.data.missing }),
    send: (request) => this.data.send(request.values.into!, request.idempotencyKey),
    readStored: (result) => of(result as unknown as Change),
    whenClosed: {
      name: () => 'the merge',
      about: 'Merge',
      reopen: this.data.reopen,
      saved: (change) => this.data.saved(change),
    },
    onSaved: (change) => {
      this.surface.close();
      this.data.saved(change);
    },
  });

  private readonly target = computed(
    () => this.data.options.find((option) => option.value === this.form.values().into) ?? null,
  );

  protected readonly consequence = computed(() => {
    const target = this.target();

    return target ? this.data.consequence(target.text) : null;
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'Nothing is merged yet.' : null,
  );
}

export function openMergeDialog(
  surfaces: Surfaces,
  title: string,
  data: MergeDialogData,
  origin?: HTMLElement,
): void {
  surfaces.open<MergeDialog, MergeDialogData>(MergeDialog, { kind: 'dialog', title, origin, data });
}
