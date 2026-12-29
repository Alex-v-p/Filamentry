/** Add a source link, or change its address or version (M29). The app never opens it. */
import { Component, computed, inject } from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { Button } from '../../../shared/ui/button/button';
import {
  EditFormDirective,
  RecordGone,
  SubmitFieldDirective,
  SubmitSummary,
  TextField,
  createEditForm,
  lengthRule,
} from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Done, ModelSaves } from '../data/model-saves';
import type { ModelStore } from '../data/model-store';
import type { SourceView } from '../data/model-types';
import { webAddressRule } from './link-rules';

type SourceSaved = components['schemas']['SourceSaved'];

interface Data {
  store: ModelStore;

  /** `null` adds one. */
  link: SourceView | null;
}

interface Values {
  url: string;

  version: string;
}

const MOST_VERSION_CHARACTERS = 120;

@Component({
  selector: 'app-link-dialog',
  imports: [
    Button,
    EditFormDirective,
    FormField,
    RecordGone,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextField,
  ],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <form class="col g16" #editor="appEditForm" [appEditForm]="form">
        <app-text-field
          appSubmitField="url"
          label="Link"
          type="url"
          [formField]="form.fields.url"
        />

        <app-text-field
          appSubmitField="version"
          label="Version"
          optional
          [formField]="form.fields.version"
        />

        @if (form.gone()) {
          <app-record-gone
            title="This link was removed"
            [typedText]="form.typedText()"
            (closed)="surface.close()"
          />
        }
      </form>

      <button surfaceOther appButton (click)="surface.requestClose()">
        {{ form.noAnswer() ? 'Close' : 'Cancel' }}
      </button>

      @if (!form.gone()) {
        <app-submit-summary surfaceNote [feedback]="editor.submission" />
      }

      @if (!form.gone()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          busyText="Saving"
          [saving]="form.saving()"
          (click)="editor.save()"
        >
          Save link
        </button>
      }
    </app-surface-frame>
  `,
})
class LinkDialog {
  protected readonly surface = injectSurface<Data>();

  private readonly store = this.surface.data.store;

  private readonly link = this.surface.data.link;

  private readonly api = inject(ApiClient);

  private readonly saves = inject(ModelSaves);

  private readonly surfaces = inject(Surfaces);

  protected readonly form = createEditForm<Values, Done>({
    id: `link-${this.surface.data.link?.id ?? `new-${this.surface.data.store.modelId()}`}`,
    item: { noun: 'model', id: this.surface.data.store.modelId()! },
    record: {
      values: {
        url: this.surface.data.link?.url ?? '',
        version: this.surface.data.link?.version_text ?? '',
      },
      version: this.surface.data.link ? 0 : null,
    },
    fields: {
      url: { label: 'Link', noun: 'the link' },
      version: { label: 'Version', noun: 'the version' },
    },
    rules: (path) => {
      webAddressRule(path.url, true);
      lengthRule(path.version, MOST_VERSION_CHARACTERS);
    },
    send: (request) => {
      const body = {
        url: request.values.url.trim(),
        label: this.link?.label ?? null,
        version_text: request.values.version.trim() || null,
      };
      const idempotencyKey = request.idempotencyKey;

      return this.link
        ? this.api.put('/api/v1/library/sources/{source_id}', {
            path: { source_id: this.link.id },
            body,
            idempotencyKey,
          })
        : this.api.post('/api/v1/library/models/{model_id}/sources', {
            path: { model_id: this.store.modelId()! },
            body,
            idempotencyKey,
          });
    },
    readStored: (result) => of(result as unknown as Done),
    whenClosed: {
      name: () => 'the link',
      about: 'Source link',
      reopen: () =>
        openLinkDialog(this.surfaces, this.surface.data, document.activeElement as HTMLElement),
      saved: (done) => this.finish(done),
    },
    onSaved: (done) => {
      this.surface.close();
      this.finish(done);
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'The link isn’t saved.' : null,
  );

  private finish(done: Done): void {
    const isThere = (done as Partial<SourceSaved>).already_saved === true;

    this.saves.saved(done, isThere ? 'This link was already there' : 'Link saved', () =>
      this.store.reload(),
    );
  }
}

export function openLinkDialog(surfaces: Surfaces, data: Data, origin: HTMLElement): void {
  surfaces.open<LinkDialog, Data>(LinkDialog, {
    kind: 'dialog',
    title: data.link ? 'Change link or version' : 'Add a link',
    data,
    origin,
  });
}
