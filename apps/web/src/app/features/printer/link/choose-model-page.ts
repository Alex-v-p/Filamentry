/** "Which model is this?" (J7): candidates with their facts, a search, and nothing until the button. */
import {
  Component,
  ElementRef,
  DestroyRef,
  computed,
  inject,
  linkedSignal,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { SearchField } from '../../../shared/ui/forms/fields/search-field';
import { Icon } from '../../../shared/ui/icon/icon';
import { protectChanges } from '../../../shared/ui/surface';
import { printerLinks } from '../printer-links';
import { attemptName } from '../prints/print-words';
import { Candidate, factRows } from './candidate-words';
import { ModelLinking } from './model-linking';

const MODELS_SHOWN = 8;

@Component({
  selector: 'app-choose-model-page',
  imports: [Icon, LoadContent, LoadSkeleton, LoadState, RouterLink, SearchField],
  host: { class: 'col g24' },
  template: `
    <h1 class="t1" tabindex="-1">Which model is this?</h1>

    <app-load-state
      [resource]="print"
      failedTitle="This print didn’t load"
      safeText="Nothing is lost."
      what="Loading the print"
    >
      <ng-template appLoadSkeleton>
        <div class="skel h-24" aria-hidden="true"></div>
      </ng-template>

      <ng-template appLoadContent>
        <div class="col g24 max-w-2xl">
          <p class="m">{{ name() }}</p>

          @if (needsModel() && !chosen()) {
            <p role="alert">Choose a model to link this print to.</p>
          }
          <fieldset class="col g12">
            <legend class="sr">Models</legend>

            @for (candidate of cards(); track candidate.plate_id) {
              <label class="panel row g12 top p-4">
                <input
                  type="radio"
                  name="candidate"
                  [checked]="chosen()?.plate_id === candidate.plate_id"
                  (change)="picked.set(candidate.plate_id)"
                />

                <span class="col g4 grow">
                  <b>{{ candidate.model_name }}</b>

                  @if (candidate.plate_count > 1) {
                    <span class="s m">{{ candidate.plate_name }}</span>
                  }

                  <span class="s">
                    @for (fact of facts(candidate); track fact.label) {
                      <span class="mr-4">{{ fact.label }}: {{ fact.answer }}</span>
                    }
                  </span>

                  @if (candidate.already_printed) {
                    <span class="s m">Already printed</span>
                  }
                </span>
              </label>
            }
          </fieldset>

          @if (searchedModel()) {
            <button type="button" class="btn sm quiet self-start" (click)="searchedModel.set(null)">
              <app-icon name="x" />
              Remove the model you looked up
            </button>

            @if (searched.data() && !searched.data()!.items.length) {
              <p class="s m">This model has no plate that this print can be linked to.</p>
            }
          }

          @if (plates.data()?.plates; as list) {
            <fieldset class="col g8">
              <legend class="b">Which plate?</legend>

              @for (plate of list; track plate.plate_id) {
                <label class="row g8">
                  <input
                    type="radio"
                    name="plate"
                    [checked]="plateId() === plate.plate_id"
                    (change)="pickedPlate.set(plate.plate_id)"
                  />
                  {{ plate.name }}

                  @if (plate.plan?.plate) {
                    <span class="s m">In your plan</span>
                  }
                </label>
              }
            </fieldset>
          }

          <div class="col g8">
            <app-search-field
              label="Search another model"
              placeholder="Search another model"
              (searched)="text.set($event.trim())"
            />

            @if (text()) {
              <ul class="col g4">
                @for (model of found.data()?.items ?? []; track model.id) {
                  <li>
                    <button
                      type="button"
                      class="btn quiet w-full justify-start"
                      (click)="lookUp(model.id)"
                    >
                      {{ model.name }}
                    </button>
                  </li>
                } @empty {
                  @if (found.data()) {
                    <li class="b">Nothing matches “{{ text() }}”</li>
                  } @else if (found.problem()) {
                    <li class="st bad" role="alert">Search didn’t work</li>
                  }
                }
              </ul>
            }
          </div>

          <div class="row g8 wrap">
            <button
              type="button"
              class="btn pri"
              [attr.aria-disabled]="isOff() || null"
              (click)="link()"
            >
              {{ chosen() ? 'Link to ' + chosen()!.model_name : 'Link' }}
            </button>

            <button
              type="button"
              class="btn"
              [attr.aria-disabled]="isOff() || null"
              (click)="notInLibrary()"
            >
              It’s not in my library
            </button>

            <a class="btn quiet" [routerLink]="links.print(printId())">Cancel</a>
          </div>
        </div>
      </ng-template>
    </app-load-state>
  `,
})
export class ChooseModelPage {
  private readonly api = inject(ApiClient);

  private readonly route = inject(ActivatedRoute);

  private readonly router = inject(Router);

  private readonly linking = inject(ModelLinking);

  private readonly connection = inject(Connection);

  protected readonly links = printerLinks;

  protected readonly facts = factRows;

  protected readonly printId = toSignal(
    this.route.paramMap.pipe(map((params) => params.get('id')!)),
    {
      requireSync: true,
    },
  );

  protected readonly print = createResource({
    params: () => this.printId(),
    load: (attempt_id) =>
      this.api.get('/api/v1/printer/attempts/{attempt_id}', { path: { attempt_id } }),
  });

  protected readonly candidates = createResource({
    params: () => this.printId(),
    load: (attempt_id) =>
      this.api.get('/api/v1/printer/attempts/{attempt_id}/candidates', { path: { attempt_id } }),
  });

  protected readonly text = signal('');

  protected readonly searchedModel = signal<string | null>(null);

  protected readonly found = createResource({
    params: () => this.text() || undefined,
    load: (text) =>
      this.api.get('/api/v1/catalogue/models', { query: { text, limit: MODELS_SHOWN } }),
    keepPrevious: true,
  });

  protected readonly searched = createResource({
    params: () => {
      const model_id = this.searchedModel();

      return model_id ? { attempt_id: this.printId(), model_id } : undefined;
    },
    load: ({ attempt_id, model_id }) =>
      this.api.get('/api/v1/printer/attempts/{attempt_id}/candidates', {
        path: { attempt_id },
        query: { model_id },
      }),
  });

  /** A model the owner looked up stands first. */
  protected readonly cards = computed<Candidate[]>(() => {
    const own = this.searchedModel() ? (this.searched.data()?.items ?? []) : [];
    const rest = this.candidates.data()?.items ?? [];

    return [...own, ...rest.filter((one) => !own.some((other) => other.plate_id === one.plate_id))];
  });

  /** The first is chosen until the owner picks another; nothing is linked before the button. */
  protected readonly picked = linkedSignal<Candidate[], string | null>({
    source: this.cards,
    computation: (cards) => cards[0]?.plate_id ?? null,
  });

  protected readonly chosen = computed(
    () => this.cards().find((card) => card.plate_id === this.picked()) ?? null,
  );

  protected readonly plates = createResource({
    params: () => {
      const chosen = this.chosen();

      return chosen && chosen.plate_count > 1 ? chosen.model_id : undefined;
    },
    load: (model_id) =>
      this.api.get('/api/v1/imports/models/{model_id}/plates', { path: { model_id } }),
  });

  protected readonly pickedPlate = linkedSignal(() => this.chosen()?.plate_id ?? null);

  protected readonly plateId = computed(() => this.pickedPlate());

  protected readonly name = computed(() => {
    const print = this.print.data();

    return print ? attemptName(print) : '';
  });

  private readonly isSaving = signal(false);

  protected readonly isOff = computed(() => this.isSaving() || this.connection.isOffline());

  private readonly isLinked = signal(false);

  private isGone = false;

  constructor() {
    inject(DestroyRef).onDestroy(() => (this.isGone = true));

    protectChanges(() => (this.hasChoice() ? `${this.name()} isn’t linked yet.` : null));
  }

  /** Another model or plate than the one the page chose itself. */
  private hasChoice(): boolean {
    const first = this.candidates.data()?.items[0]?.plate_id ?? null;
    const isOtherModel = this.searchedModel() !== null || this.picked() !== first;
    const isOtherPlate = this.pickedPlate() !== (this.chosen()?.plate_id ?? null);

    return !this.isLinked() && (isOtherModel || isOtherPlate);
  }

  protected lookUp(modelId: string): void {
    this.searchedModel.set(modelId);
    this.text.set('');
  }

  protected readonly needsModel = signal(false);
  private readonly host = inject(ElementRef<HTMLElement>);
  protected link(): void {
    const chosen = this.chosen();

    if (!chosen) {
      this.needsModel.set(true);
      (this.host.nativeElement as HTMLElement)
        .querySelector<HTMLElement>('input:not([type=radio]),[role=combobox]')
        ?.focus();
    }
    if (chosen) {
      void this.save(this.plateId(), chosen);
    }
  }

  protected notInLibrary(): void {
    void this.save(null);
  }

  private async save(plateId: string | null, model?: Candidate): Promise<void> {
    const print = this.print.data();

    if (!print || this.isOff()) {
      return;
    }

    this.isSaving.set(true);

    await this.linking.link(
      {
        print,
        name: attemptName(print),
        plateId,
        modelName: model?.model_name,
        modelId: model?.model_id,
      },
      {
        ended: (worked) => this.ended(print.id, worked),
        again: () => void this.save(plateId, model),
      },
    );
  }

  private ended(printId: string, worked: boolean): void {
    this.isSaving.set(false);

    if (!worked) {
      this.print.reload();
      return;
    }

    this.isLinked.set(true);

    if (!this.isGone) {
      void this.router.navigateByUrl(printerLinks.print(printId), { replaceUrl: true });
    }
  }
}
