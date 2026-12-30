import { Component, DOCUMENT, computed, effect, inject, signal, untracked } from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { Router } from '@angular/router';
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
  sameGrams,
} from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';
import { colourOf, materialOf } from '../forms/description';
import { MaterialColourFields } from '../forms/material-colour-fields';
import { PurchaseFields } from '../forms/purchase-fields';
import { SpoolChanges } from '../forms/spool-changes';
import {
  ADD_FIELDS,
  AddValues,
  addBody,
  addRules,
  emptyValues,
  notAddedSentence,
} from './add-values';
import { FilamentLeft } from './filament-left';
import { focusNewRow } from './focus-new-row';
import { HowMuchFields } from './how-much-fields';

type SpoolView = components['schemas']['SpoolView'] & { event_id?: string | null };

export interface AddSpoolData {
  /** Filled in as the name, from "Add a spool called …"; else empty. */
  name: string;

  /** The drawer that the new spool is for; none when the owner adds from the page. */
  asker?: SpoolAsker;
}

export interface AddedSpool {
  spool?: SpoolView;
  spoolId: string;
}

/** A drawer that waits below for the spool it asked for (D4, "Added from a picker"). */
export interface SpoolAsker {
  includeSpool?: boolean;
  /** Its own for every drawer that asks. */
  key: string;

  /** False once that drawer is gone. */
  isOpen: () => boolean;

  take: (added: AddedSpool) => void;
}

/** "Add a spool" (H4, H16, H26). */
@Component({
  selector: 'app-add-spool-drawer',
  imports: [
    Button,
    EditFormDirective,
    FilamentLeft,
    FormField,
    HowMuchFields,
    Icon,
    MaterialColourFields,
    PurchaseFields,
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
        <p class="s m">A code is assigned on save. Name is optional.</p>

        <button
          type="button"
          class="btn min-h-11 self-start"
          [attr.aria-pressed]="blackPla()"
          [disabled]="form.saving() || form.noAnswer()"
          (click)="toggleBlackPla()"
        >
          Black PLA
        </button>

        @if (form.values().howMuch !== 'weigh' && (form.values().gross || form.values().tare)) {
          <p role="alert">
            This choice leaves out the scale reading and empty weight. Choose Weigh to keep them.
          </p>
        }
        <app-how-much-fields
          [howMuch]="form.fields.howMuch"
          [gross]="form.fields.gross"
          [tareAnswer]="form.fields.tareAnswer"
          [tare]="form.fields.tare"
          [rough]="form.fields.rough"
          [full]="form.fields.full"
          [locked]="form.saving() || form.noAnswer()"
        />

        @if (form.values().howMuch !== 'unknown') {
          <app-filament-left
            [values]="form.values()"
            [colour]="colourHex()"
            [similar]="start.data()?.empty_weight ?? null"
            (use)="useEmptyWeight($event)"
          />
        }

        <button
          type="button"
          class="row g8 min-h-11 self-start py-2 font-medium"
          [attr.aria-expanded]="isMoreShown()"
          (click)="showsMore.set(!isMoreShown())"
        >
          <app-icon [name]="isMoreShown() ? 'down' : 'right'" />
          More
        </button>

        <div class="col g16" [style.display]="isMoreShown() ? null : 'none'">
          <app-text-field
            appSubmitField="name"
            label="Name"
            optional
            [formField]="form.fields.name"
            hint="Leave blank for an automatic name."
          />

          <app-material-colour-fields
            [locked]="form.saving() || form.noAnswer()"
            [material]="form.fields.material"
            [materialOther]="form.fields.materialOther"
            [colour]="form.fields.colour"
            [otherColour]="form.fields.otherColour"
          />

          <app-purchase-fields
            [showFull]="form.values().howMuch !== 'full'"
            [brand]="form.fields.brand"
            [family]="form.fields.family"
            [finish]="form.fields.finish"
            [lot]="form.fields.lot"
            [price]="form.fields.price"
            [full]="form.fields.full"
            priceHint="For a full spool. Used to show what a print costs."
          />
        </div>
      </form>

      @if (!form.noAnswer()) {
        <app-submit-summary surfaceNote [feedback]="editor.submission" />
      } @else {
        <p surfaceNote role="status">No answer yet. It may have worked.</p>
      }
      @if (form.noAnswer()) {
        <button surfaceMain appButton type="button" (click)="form.save()">Check again</button>
      }

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        {{ form.noAnswer() ? 'Close' : 'Cancel' }}
      </button>

      @if (!form.noAnswer()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          busyText="Adding"
          [saving]="form.saving()"
          (click)="form.noAnswer() ? form.save() : editor.save()"
        >
          Add spool
        </button>
      }
    </app-surface-frame>
  `,
})
export class AddSpoolDrawer {
  private readonly api = inject(ApiClient);

  private readonly changes = inject(SpoolChanges);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  private readonly document = inject(DOCUMENT);

  protected readonly surface = injectSurface<AddSpoolData, AddedSpool>();

  protected readonly showsMore = signal(false);

  private readonly askedBy = this.surface.data.asker?.key ?? '';

  protected readonly form = createEditForm<AddValues, SpoolView>({
    id: 'add-spool',
    record: { values: emptyValues(this.surface.data.name, this.askedBy), version: null },
    fields: ADD_FIELDS,
    rules: addRules,
    send: (request) =>
      this.api.post('/api/v1/spools', {
        body: addBody(request.values) as components['schemas']['AddSpoolRequest'],
        idempotencyKey: request.idempotencyKey,
      }),
    readStored: (result) => of(result as unknown as SpoolView),
    explain: (problem): FieldRefusals<AddValues> | null => {
      if (problem.code !== 'label_in_use') {
        return null;
      }

      const name: string = this.form.values().name.trim();
      const free: string | null | undefined = this.start.data()?.name;
      const message = `You already have a ${name}.${free ? ` Try ${free}.` : ''}`;

      return { name: { message } };
    },
    whenClosed: {
      name: (values) => values.name || 'the spool',
      about: 'New spool',
      reopen: () => void openAddSpoolDrawer(this.surfaces, this.surface.data),
      doing: (values) => `adding ${values.name || 'a spool'}`,
      savedText: (values) => `${values.name || 'Spool'} added`,
      saved: (spool) => this.announce(spool),
    },
    onSaved: (spool) => {
      const isOwnPage = this.router.url.startsWith(filamentLinks.addSpool);

      // An earlier add that this drawer only went on with leaves the drawer below as it was.
      const isForThisAsker = this.form.values().askedBy === this.askedBy;

      this.announce(spool);
      this.surface.close(
        isForThisAsker
          ? { spoolId: spool.id, ...(this.surface.data.asker?.includeSpool ? { spool } : {}) }
          : undefined,
      );

      if (isOwnPage) {
        focusNewRow(this.document, filamentLinks.spool(spool.id));
      }
    },
  });

  private readonly wanted = computed(() => {
    const values = this.form.values();
    const colour = colourOf(values)?.name;

    return {
      colour: colour || undefined,
      material: materialOf(values) || undefined,
      brand: values.brand.trim() || undefined,
    };
  });

  protected readonly start = createResource({
    params: () => this.wanted(),
    load: (query) => this.api.get('/api/v1/filament/new-spool', { query }),
    keepPrevious: true,
  });

  protected readonly colourHex = computed(() => colourOf(this.form.values())?.hex ?? null);

  protected readonly blackPla = computed(() => {
    const { colour, material } = this.form.values();
    return colour === 'Black' && material === 'PLA';
  });

  protected toggleBlackPla(): void {
    const clear = this.blackPla();
    this.form.fields.material().value.set(clear ? null : 'PLA');
    this.form.fields.colour().value.set(clear ? null : 'Black');
  }

  protected readonly isMoreShown = computed(() => {
    const visible = ['gross', 'tare', 'rough'];
    if (this.form.values().howMuch === 'full') {
      visible.push('full');
    }

    return (
      this.showsMore() ||
      (this.form.attempts() > 0 &&
        this.form.mistakes().some(({ field }) => !field || !visible.includes(field)))
    );
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? notAddedSentence(this.form.values().name) : null,
  );

  constructor() {
    // After an error keep More open while the owner corrects the value.
    effect(() => {
      if (this.isMoreShown() && !this.showsMore()) {
        this.showsMore.set(true);
      }
    });

    effect(() => {
      const { askedBy } = this.form.values();
      // What was sent keeps its asker; anything else is sent for this drawer.
      const isSent = this.form.saving() || this.form.noAnswer();

      if (!isSent && askedBy !== this.askedBy) {
        untracked(() => this.form.fields.askedBy().value.set(this.askedBy));
      }
    });

    effect(() => {
      const { tare, tareCopiedFrom, copiedTare } = this.form.values();

      if (tareCopiedFrom !== null && !sameGrams(tare, copiedTare)) {
        untracked(() => this.form.fields.tareCopiedFrom().value.set(null));
      }
    });
  }

  protected useEmptyWeight(similar: components['schemas']['SimilarEmptyWeight']): void {
    this.form.fields.copiedTare().value.set(similar.tare_g);
    this.form.fields.tareAnswer().value.set('know');
    this.form.fields.tare().value.set(similar.tare_g);
    this.form.fields.tareCopiedFrom().value.set(similar.label);
  }

  private announce(spool: SpoolView): void {
    this.changes.added.set(spool);
    const code = spool.code === spool.label ? '' : `, code ${spool.code}`;
    this.changes.changed();
    this.changes.announce(`${spool.label} added${code}`, spool.event_id, () => {
      const link = filamentLinks.labels([spool.id]);
      void this.router.navigate([link.path], { queryParams: link.query });
    });
  }
}

/**
 * With an asker that is still open, the drawer lies on top of it, so that what was typed there
 * stays, and hands it the new spool. That is so again when the add is opened again from a message.
 */
export function openAddSpoolDrawer(surfaces: Surfaces, data: AddSpoolData): SurfaceRef<AddedSpool> {
  const { asker } = data;
  const drawer = surfaces.open<AddSpoolDrawer, AddSpoolData, AddedSpool>(AddSpoolDrawer, {
    kind: 'drawer',
    title: 'Add a spool',
    keepsBelow: asker?.isOpen() ?? false,
    data,
  });

  if (asker) {
    void drawer.closed.then((added) => {
      if (added && asker.isOpen()) {
        asker.take(added);
      }
    });
  }

  return drawer;
}
