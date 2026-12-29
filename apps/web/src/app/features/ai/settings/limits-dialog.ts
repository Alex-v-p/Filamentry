import { Component, computed, inject } from '@angular/core';
import { FormField, SchemaPathTree, validate } from '@angular/forms/signals';
import { Router } from '@angular/router';
import { map, of } from 'rxjs';

import type { AiSettings } from '../../../core/ai/ai-state';
import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { Button } from '../../../shared/ui/button/button';
import {
  ConflictChoice,
  ConflictValues,
  EditFormDirective,
  FieldDescriptions,
  SubmitFieldDirective,
  SubmitSummary,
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

const sameLimit = (typed: string, stored: string) => !typed.trim() || typed.trim() === stored;

const FIELDS: FieldDescriptions<LimitValues> = {
  waiting: { label: LIMITS.waiting.label, noun: 'the maximum waiting jobs', same: sameLimit },
  timeout: { label: LIMITS.timeout.label, noun: 'the time to give up after', same: sameLimit },
  dropAfter: { label: LIMITS.dropAfter.label, noun: 'the time to drop after', same: sameLimit },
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
    ConflictChoice,
    ConflictValues,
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
    <form #editor="appEditForm" [appEditForm]="form">
      <app-surface-frame hasCross [unsaved]="unsaved()">
        <div class="col g16">
          <app-text-field
            appSubmitField="waiting"
            [label]="limits.waiting.label"
            inputmode="numeric"
            [formField]="form.fields.waiting"
          />

          <app-text-field
            appSubmitField="timeout"
            [label]="limits.timeout.label + ' (s)'"
            inputmode="numeric"
            [formField]="form.fields.timeout"
          />

          <app-text-field
            appSubmitField="dropAfter"
            [label]="limits.dropAfter.label + ' (h)'"
            inputmode="numeric"
            [formField]="form.fields.dropAfter"
          />

          <p class="s m">Lowering the maximum leaves the jobs already waiting in the queue.</p>

          @if (form.question()) {
            <app-conflict-values [form]="form" />
          }
        </div>

        <button surfaceOther appButton (click)="surface.requestClose()">
          {{ form.noAnswer() ? 'Close' : 'Cancel' }}
        </button>

        @if (form.question()) {
          <app-conflict-choice surfaceMain [form]="form" what="Your limits" />
        }

        @if (!form.question()) {
          <app-submit-summary surfaceNote [feedback]="editor.submission" />
        }

        @if (!form.question()) {
          <button surfaceMain appButton kind="primary" type="submit" [saving]="form.saving()">
            Save limits
          </button>
        }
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
          queue_limit: values.waiting.trim() ? Number(values.waiting) : this.latest.queue_limit,
          run_timeout_s: values.timeout.trim() ? Number(values.timeout) : this.latest.run_timeout_s,
          background_expiry_s:
            sameLimit(values.dropAfter, recordOf(this.latest).values.dropAfter)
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
    onKeptOther: () => this.surface.close(),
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
