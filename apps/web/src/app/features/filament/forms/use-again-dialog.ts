/** "Use again, but the name is taken" (H18.21). */
import { Component, computed, inject } from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  EditFormDirective,
  FieldRefusals,
  SubmitFieldDirective,
  SubmitSummary,
  TextField,
  createEditForm,
  nameRule,
} from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import type { SpoolRef } from '../data/filament-types';
import { SpoolChanges } from './spool-changes';
import { UsedUp } from './used-up';

type UseAgainResult = components['schemas']['UseAgainResult'];

export interface UseAgainData {
  spool: SpoolRef;
}

const LONGEST_NAME = 60;

@Component({
  selector: 'app-use-again-dialog',
  imports: [
    Button,
    EditFormDirective,
    FormField,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextField,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g12" #editor="appEditForm" [appEditForm]="form">
        <app-text-field
          appSubmitField="name"
          label="Name"
          [formField]="form.fields.name"
          [mistake]="takenText()"
          [hint]="codeHint"
        />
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
        Save and use again
      </button>
    </app-surface-frame>
  `,
})
export class UseAgainDialog {
  private readonly api = inject(ApiClient);

  private readonly changes = inject(SpoolChanges);

  private readonly usedUp = inject(UsedUp);

  protected readonly surface = injectSurface<UseAgainData, boolean>();

  protected readonly spool = this.surface.data.spool;

  protected readonly codeHint = this.spool.code ? `Its code stays ${this.spool.code}.` : '';

  /** A name that is free, to suggest. */
  private readonly start = createResource({
    params: () => this.spool.colour_name ?? undefined,
    load: (colour) => this.api.get('/api/v1/filament/new-spool', { query: { colour } }),
  });

  protected readonly form = createEditForm<{ name: string }, UseAgainResult>({
    id: `use-again-${this.surface.data.spool.id}`,
    record: { values: { name: this.surface.data.spool.label }, version: null },
    fields: { name: { label: 'Name', noun: 'the name' } },
    rules: (path) => nameRule(path.name, 'Give the spool a name.', LONGEST_NAME),
    send: (request) =>
      this.api.post('/api/v1/filament/spools/{spool_id}/use-again', {
        path: { spool_id: this.spool.id },
        body: { new_label: request.values.name },
        idempotencyKey: request.idempotencyKey,
      }),
    readStored: (result) => of(result as unknown as UseAgainResult),
    explain: (problem): FieldRefusals<{ name: string }> | null =>
      problem.code === 'label_in_use'
        ? { name: { message: this.takenMessage(this.form.values().name) } }
        : null,
    whenClosed: {
      name: () => this.spool.label,
      about: 'Spool in use again',
      reopen: () => void this.usedUp.useAgain(this.spool),
      saved: () => this.changes.changed(),
    },
    onSaved: () => {
      this.changes.changed();
      this.usedUp.announceUseAgain(this.spool.id, this.form.values().name);
      this.surface.close(true);
    },
  });

  /** Shown at once: the dialog opens because the name is taken. */
  protected readonly takenText = computed(() =>
    this.form.values().name === this.spool.label ? this.takenMessage(this.spool.label) : null,
  );

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'You haven’t saved this spool.' : null,
  );

  private takenMessage(name: string): string {
    const free = this.start.data()?.name;

    return `You already have a ${name}.${free ? ` Try ${free}.` : ''}`;
  }
}

export function openUseAgainDialog(surfaces: Surfaces, data: UseAgainData): SurfaceRef<boolean> {
  return surfaces.open<UseAgainDialog, UseAgainData, boolean>(UseAgainDialog, {
    kind: 'dialog',
    title: `Use ${data.spool.label} again`,
    data,
  });
}
