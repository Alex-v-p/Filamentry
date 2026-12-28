import { Component, computed, inject } from '@angular/core';
import { FormField, SchemaPathTree, validate } from '@angular/forms/signals';
import { Router } from '@angular/router';
import { map, of } from 'rxjs';

import type { AiSettings } from '../../../core/ai/ai-state';
import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import {
  EditFormDirective,
  FieldDescriptions,
  SaveProblem,
  TextField,
  createEditForm,
} from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { AiSettingsActions } from './ai-settings-actions';
import { LIMITS, LimitValues, limitError } from './limits';
import { settingsLinks } from './settings-links';
import { settingsUpdate } from './settings-words';

type Saved = components['schemas']['AiSettingsSaved'];

const FIELDS: FieldDescriptions<LimitValues> = {
  waiting: { label: LIMITS.waiting.label, noun: 'the maximum waiting jobs' },
  timeout: { label: LIMITS.timeout.label, noun: 'the time to give up after' },
  dropAfter: { label: LIMITS.dropAfter.label, noun: 'the time to drop after' },
};

export function hours(seconds: number): number {
  return seconds / 3_600;
}

function recordOf(settings: AiSettings) {
  return {
    values: {
      waiting: String(settings.queue_limit),
      timeout: String(settings.run_timeout_s),
      dropAfter: String(hours(settings.background_expiry_s)),
    },
    version: settings.version,
    changedAt: null,
  };
}

function checkLimit(
  path: SchemaPathTree<LimitValues>,
  field: keyof LimitValues,
  unchanged?: () => string,
): void {
  validate(path[field], ({ value }) => {
    const message = value() === unchanged?.() ? null : limitError(field, value());

    return message ? { kind: 'range', message } : null;
  });
}

@Component({
  selector: 'app-ai-limits-dialog',
  imports: [
    Button,
    EditFormDirective,
    FormField,
    SaveProblem,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextField,
  ],
  template: `
    <form novalidate [appEditForm]="form" [saveUnavailable]="connection.isOffline()">
      <app-surface-frame hasCross [unsaved]="unsaved()">
        <div class="col g16">
          <app-text-field
            [label]="limits.waiting.label"
            inputmode="numeric"
            [formField]="form.fields.waiting"
          />

          <app-text-field
            [label]="limits.timeout.label + ' (s)'"
            inputmode="numeric"
            [formField]="form.fields.timeout"
          />

          <app-text-field
            [label]="limits.dropAfter.label + ' (h)'"
            inputmode="numeric"
            [formField]="form.fields.dropAfter"
          />

          <p class="s m">Lowering the maximum leaves the jobs already waiting in the queue.</p>

          <app-save-problem what="Your limits" [form]="form" />
        </div>

        <button surfaceOther appButton (click)="surface.requestClose()">
          {{ form.noAnswer() ? 'Close' : 'Cancel' }}
        </button>

        <button
          surfaceMain
          appButton
          kind="primary"
          type="submit"
          [saving]="form.saving()"
          [unavailable]="connection.isOffline()"
        >
          Save limits
        </button>
      </app-surface-frame>
    </form>
  `,
})
export class AiLimitsDialog {
  private readonly api = inject(ApiClient);
  private readonly actions = inject(AiSettingsActions);
  private readonly router = inject(Router);
  private readonly toasts = inject(Toasts);

  protected readonly surface = injectSurface<AiSettings>();
  protected readonly connection = inject(Connection);
  protected readonly limits = LIMITS;

  private latest = this.surface.data;

  protected readonly form = createEditForm<LimitValues, Saved>({
    id: 'ai-limits',
    fields: FIELDS,
    record: recordOf(this.latest),
    rules: (path) => {
      checkLimit(path, 'waiting');
      checkLimit(path, 'timeout');
      checkLimit(path, 'dropAfter', () => recordOf(this.latest).values.dropAfter);
    },
    send: ({ values, version, idempotencyKey }) =>
      this.actions.writeSettings(
        {
          ...settingsUpdate(this.latest),
          version: version ?? this.latest.version,
          queue_limit: Number(values.waiting),
          run_timeout_s: Number(values.timeout),
          background_expiry_s:
            values.dropAfter === recordOf(this.latest).values.dropAfter
              ? this.latest.background_expiry_s
              : Number(values.dropAfter) * 3_600,
        },
        idempotencyKey,
      ),
    readCurrent: () =>
      this.api.get('/api/v1/ai/settings').pipe(
        map((settings) => {
          this.latest = settings;

          return recordOf(settings);
        }),
      ),
    readStored: (result) => of(result as unknown as Saved),
    onSaved: () => {
      this.actions.changed();
      this.surface.close();
      this.toasts.success('AI limits saved');
    },
    whenClosed: {
      name: () => 'Your AI limits',
      about: 'AI limits',
      address: settingsLinks.limits,
      reopen: () => void this.router.navigateByUrl(settingsLinks.limits),
      saved: () => this.actions.changed(),
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'Your AI limits aren’t saved.' : null,
  );
}

export function openLimitsDialog(
  surfaces: Surfaces,
  settings: AiSettings,
  origin?: HTMLElement,
): void {
  surfaces.open<AiLimitsDialog, AiSettings>(AiLimitsDialog, {
    kind: 'dialog',
    title: 'Change limits',
    origin,
    data: settings,
  });
}
