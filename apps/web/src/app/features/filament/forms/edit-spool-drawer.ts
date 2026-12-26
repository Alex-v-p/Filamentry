import {
  Component,
  computed,
  effect,
  inject,
  untracked,
  viewChild,
  ElementRef,
  afterRenderEffect,
} from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { map, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import {
  ConflictChoice,
  ConflictValues,
  EditFormDirective,
  FieldRefusals,
  MistakeSummary,
  SaveProblem,
  TextField,
  createEditForm,
} from '../../../shared/ui/forms';
import {
  MovesFocusOn,
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import {
  DESCRIPTION_FIELDS,
  DescriptionValues,
  EMPTY_DESCRIPTION,
  descriptionBody,
  descriptionOf,
  descriptionRules,
} from './description';
import { MaterialColourFields } from './material-colour-fields';
import { PurchaseFields } from './purchase-fields';
import { SpoolChanges } from './spool-changes';

type SpoolView = components['schemas']['SpoolView'];

export interface EditSpoolData {
  spoolId: string;

  /** The field that gets the focus. */
  field: 'price' | null;
}

/** Changing a spool's own details (H18.1 to H18.5). */
@Component({
  selector: 'app-edit-spool-drawer',
  imports: [
    Button,
    ConflictChoice,
    ConflictValues,
    EditFormDirective,
    FormField,
    MaterialColourFields,
    MistakeSummary,
    MovesFocusOn,
    PurchaseFields,
    SaveProblem,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TextField,
  ],
  template: `
    <app-surface-frame [heading]="heading()" [unsaved]="unsaved()">
      @if (spool.data()) {
        <form class="col g16" #editor="appEditForm" [appEditForm]="form">
          <app-mistake-summary />

          <app-text-field label="Name" [formField]="form.fields.name" />

          <app-material-colour-fields
            [material]="form.fields.material"
            [materialOther]="form.fields.materialOther"
            [colour]="form.fields.colour"
            [otherColour]="form.fields.otherColour"
          />

          <app-purchase-fields
            [brand]="form.fields.brand"
            [family]="form.fields.family"
            [finish]="form.fields.finish"
            [lot]="form.fields.lot"
            [price]="form.fields.price"
            [full]="form.fields.full"
            priceHint="For a full spool. Changing it also updates the cost of older prints."
          />

          @if (form.question()) {
            <app-conflict-values [form]="form" />
          } @else {
            <app-save-problem [form]="form" [what]="label()" />
          }
        </form>
      }

      @if (spool.data() && form.question()) {
        <app-conflict-choice surfaceMain [form]="form" [what]="label()" />
      }

      @if (spool.data() && !form.question()) {
        <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
          {{ form.noAnswer() ? 'Close' : 'Cancel' }}
        </button>
      }

      @if (spool.data() && !form.question()) {
        <button
          surfaceMain
          appButton
          kind="primary"
          busyText="Saving"
          [saving]="form.saving()"
          (click)="save(editorForm()!)"
        >
          Save
        </button>
      }

      @if (!spool.data() && spool.problem(); as problem) {
        <p role="alert">{{ problem.detail }}</p>

        <button type="button" class="btn sm self-start" appMovesFocusOn (click)="spool.reload()">
          Try again
        </button>
      } @else if (!spool.data()) {
        <p class="s m" role="status">Loading</p>
      }
    </app-surface-frame>
  `,
})
export class EditSpoolDrawer {
  private readonly api = inject(ApiClient);

  private readonly changes = inject(SpoolChanges);

  private readonly toasts = inject(Toasts);

  private readonly surfaces = inject(Surfaces);

  protected readonly surface = injectSurface<EditSpoolData>();

  private readonly spoolId = this.surface.data.spoolId;

  private readonly purchase = viewChild(PurchaseFields);

  protected readonly editorForm = viewChild<EditFormDirective>('editor');

  private hasFocusedPrice = false;

  /** Read again after a change elsewhere or a lost answer, so newer than what was loaded. */
  private latest: SpoolView | undefined;

  protected readonly spool = createResource({
    params: () => this.spoolId,
    load: (id) => this.api.get('/api/v1/spools/{spool_id}', { path: { spool_id: id } }),
  });

  protected readonly label = computed(() => this.spool.data()?.label ?? 'The spool');

  protected readonly heading = computed(() => {
    const spool = this.spool.data();

    return spool ? ['Edit', spool.label, spool.code].filter(Boolean).join(' ') : 'Edit';
  });

  protected readonly form = createEditForm<DescriptionValues, SpoolView>({
    id: `edit-spool-${this.surface.data.spoolId}`,
    item: { noun: 'spool', id: this.surface.data.spoolId },
    record: { values: EMPTY_DESCRIPTION, version: 0 },
    fields: DESCRIPTION_FIELDS,
    rules: (path) =>
      descriptionRules(path, {
        colour: () => this.spool.data()?.colour_name === null,
        full: () => this.spool.data()?.bought_net_g === null,
      }),
    send: (request) =>
      this.api.put('/api/v1/spools/{spool_id}', {
        path: { spool_id: this.spoolId },
        body: {
          ...descriptionBody(request.values, this.latest ?? this.spool.data()),
          notes: this.spool.data()?.notes ?? null,
          version: request.version!,
        },
        idempotencyKey: request.idempotencyKey,
      }),
    readStored: () => this.readSpool(),
    readCurrent: () =>
      this.readSpool().pipe(
        map((spool) => ({
          values: descriptionOf(spool),
          version: spool.version,
          changedAt: null,
        })),
      ),
    explain: (problem): FieldRefusals<DescriptionValues> | null => {
      if (problem.code !== 'label_in_use') {
        return null;
      }

      const name: string = this.form.values().name.trim();

      return { name: { message: `You already have a ${name}.` } };
    },
    whenClosed: {
      name: () => this.label(),
      about: 'Spool',
      reopen: () => void openEditSpoolDrawer(this.surfaces, this.surface.data),
      saved: (spool) => this.finish(spool),
    },
    onSaved: (spool) => {
      this.surface.close();
      this.finish(spool);
    },
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'You haven’t saved this spool.' : null,
  );

  private readonly conflictValues = viewChild(ConflictValues, { read: ElementRef<HTMLElement> });

  constructor() {
    // Both values stand at the end of the form, behind the buttons that choose between them.
    afterRenderEffect(() => {
      this.conflictValues()?.nativeElement.scrollIntoView?.({ block: 'nearest' });
    });

    effect(() => {
      const spool = this.spool.data();

      if (spool) {
        untracked(() => this.form.load({ values: descriptionOf(spool), version: spool.version }));
      }
    });

    effect(() => {
      const purchase = this.purchase();

      if (purchase && this.surface.data.field === 'price' && !this.hasFocusedPrice) {
        this.hasFocusedPrice = true;

        // After the drawer has given its first field the focus.
        setTimeout(() => purchase.focusPrice());
      }
    });
  }

  protected save(editor: EditFormDirective): void {
    if (!this.form.changed()) {
      this.surface.close();
      return;
    }

    void editor.save();
  }

  private readSpool() {
    return this.api
      .get('/api/v1/spools/{spool_id}', { path: { spool_id: this.spoolId } })
      .pipe(tap((spool) => (this.latest = spool)));
  }

  private finish(spool: SpoolView): void {
    this.changes.changed();
    this.toasts.success(`${spool?.label ?? this.label()} saved`);
  }
}

export function openEditSpoolDrawer(surfaces: Surfaces, data: EditSpoolData): SurfaceRef<void> {
  return surfaces.open<EditSpoolDrawer, EditSpoolData>(EditSpoolDrawer, {
    kind: 'drawer',
    title: 'Edit',
    data,
  });
}
