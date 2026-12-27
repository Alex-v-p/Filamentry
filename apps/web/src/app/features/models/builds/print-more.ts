/**
 * "Print more of this part" (Q12, Q31): a plate that holds it is added to the next plan once more.
 * Nothing changes until that plan is accepted.
 */
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { map, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadState, Note } from '../../../shared/ui/feedback';
import { RadioField, StepperField } from '../../../shared/ui/forms';
import { CalculateRun } from '../../planner/add-models/calculate-run';
import { againKey, draftWishes } from '../../planner/menus/draft-wishes';
import { BuildRequest } from './build-requests';
import { plateText, platesWith } from './build-words';

@Component({
  selector: 'app-print-more',
  imports: [Button, CalculateRun, LoadContent, LoadState, Note, RadioField, StepperField],
  host: { class: 'col g12' },
  template: `
    <h3 class="t3" tabindex="-1">Print more: {{ partName() }}</h3>

    @if (isAdded()) {
      <p class="s m" role="status">Added. Nothing changes until you accept the new plan.</p>

      <app-calculate-run autoStart="print_again" />
    } @else {
      <app-load-state
        [resource]="edit"
        variant="part"
        failedTitle="The plates didn’t load"
        safeText="Nothing is added."
        what="Loading the plates"
      >
        <ng-template appLoadContent>
          @if (choices().length === 0) {
            <p class="s m">No plate of this build holds this part.</p>
          } @else {
            <div class="col g12">
              <app-radio-field
                label="Which plate"
                [choices]="choices()"
                [value]="chosen()"
                (valueChange)="picked.set($event)"
              />

              <app-stepper-field
                label="How many times"
                [value]="times()"
                (valueChange)="times.set($event)"
                [least]="1"
                [most]="99"
              />
            </div>
          }
        </ng-template>
      </app-load-state>

      @if (request.problem()) {
        <app-note kind="bad" heading="Nothing was added" [body]="request.problem()" role="alert" />
      }

      <div class="row g8 wrap">
        <button type="button" class="btn" (click)="closed.emit()">Cancel</button>

        @if (choices().length > 0) {
          <button appButton kind="primary" [saving]="request.busy()" (click)="add()">
            Add to the next plan
          </button>
        }
      </div>
    }
  `,
})
export class PrintMore {
  private readonly api = inject(ApiClient);

  readonly projectId = input.required<string>();

  readonly partName = input.required<string>();

  readonly closed = output<void>();

  protected readonly times = signal<number | null>(1);

  protected readonly picked = signal<string | null>(null);

  protected readonly isAdded = signal(false);

  protected readonly request = new BuildRequest();

  private total: { asked: string; value: number } | null = null;

  protected readonly edit = createResource({
    params: () => this.projectId(),
    load: (projectId) =>
      this.api
        .get('/api/v1/planner/edit')
        .pipe(
          map(
            (view) =>
              view.projects.find((project) => project.project_id === projectId)?.plates ?? [],
          ),
        ),
  });

  protected readonly choices = computed(() =>
    platesWith(this.edit.data() ?? [], this.partName()).map((plate) => ({
      value: plate.plate_id,
      text: plateText(plate, this.partName()),
    })),
  );

  protected readonly chosen = computed(() => this.picked() ?? this.choices()[0]?.value ?? null);

  protected async add(): Promise<void> {
    const plateId = this.chosen();
    const times = this.times();
    const projectId = this.projectId();

    if (!plateId || times === null || times < 1 || times > 99) {
      return;
    }

    const saved = await this.request.send({ projectId, plateId, times }, (idempotencyKey) =>
      this.withWhatIsThere(projectId, plateId, times, idempotencyKey),
    );

    if (saved) {
      this.isAdded.set(true);
    }
  }

  /** The draft holds one total per plate, so what is in it already is added to. */
  private withWhatIsThere(
    projectId: string,
    plateId: string,
    times: number,
    idempotencyKey: string,
  ) {
    const asked = `${projectId}/${plateId}/${times}`;
    // A retry after a lost answer sends the same total, so nothing is added twice.
    const total$ =
      this.total?.asked === asked
        ? of(this.total.value)
        : this.api.get('/api/v1/planner/draft').pipe(
            map((draft) => {
              const before = draftWishes(draft).again.get(againKey(projectId, plateId)) ?? 0;
              const value = Math.min(before + times, 99);

              this.total = { asked, value };

              return value;
            }),
          );

    return total$.pipe(
      switchMap((total) =>
        this.api.patch('/api/v1/planner/draft', {
          body: {
            changes: [
              { kind: 'print_again', project_id: projectId, plate_id: plateId, times: total },
            ],
          },
          idempotencyKey,
        }),
      ),
    );
  }
}
