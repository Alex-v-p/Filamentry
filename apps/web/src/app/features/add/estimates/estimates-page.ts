/** `/add/:importId/estimates`: grams and time typed in for the plates of one file (B7, B59). */
import {
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { EstimateForm } from '../../../shared/estimate/estimate-form';
import type { EstimatePlate } from '../../../shared/estimate/estimate-values';
import { Note } from '../../../shared/ui/feedback';
import { protectChanges } from '../../../shared/ui/surface/leave-page';
import { Toasts } from '../../../shared/ui/toast';
import type { components } from '../../../core/api/generated/api';
import { DraftStore } from '../data/draft-store';
import { importLinks } from '../data/import-links';
import { ImportsApi } from '../data/imports-api';

type TypedEstimate = components['schemas']['TypedEstimateIn'];

@Component({
  selector: 'app-estimates-page',
  imports: [EstimateForm, Note, RouterLink],
  host: { class: 'block' },
  template: `
    <div class="col g24 max-w-xl">
      <h1 class="t1" data-page-title>Enter estimates</h1>

      @if (store()?.problem(); as problem) {
        <app-note kind="bad" heading="This file didn’t load" [body]="problem.detail">
          <button noteAction type="button" class="btn sm" (click)="store()!.load()">
            Try again
          </button>
        </app-note>
      }

      @if (store()?.notice()) {
        <app-note kind="warn" [heading]="store()!.notice()" />
      }

      @if (store()?.notSaved(); as problem) {
        <app-note kind="bad" heading="The estimates aren’t saved" [body]="problem.detail" />
      }

      @if (lost().length > 0) {
        <app-note
          kind="warn"
          heading="Your estimates are for a plate that isn’t here"
          body="The file can’t be added while they are kept."
        >
          <button noteAction type="button" class="btn sm" (click)="removeLost()">
            Remove these estimates
          </button>
        </app-note>
      }

      @if (!review()) {
        @if (!store()?.problem()) {
          <p class="s m">Loading</p>
        }
      } @else if (plates().length === 0) {
        <p class="s">No plate of this file needs figures from you.</p>

        <a class="btn self-start" [routerLink]="back()">Back</a>
      } @else {
        <app-estimate-form [plates]="plates()" [typed]="typed()" />

        <div class="row g8">
          <button
            type="button"
            class="btn pri"
            [attr.aria-disabled]="isSaving() || null"
            (click)="save()"
          >
            {{ isSaving() ? 'Saving' : 'Save estimates' }}
          </button>

          <a class="btn" [routerLink]="back()">Cancel</a>
        </div>
      }
    </div>
  `,
})
export class EstimatesPage {
  /** From the address. */
  readonly importId = input.required<string>();

  /** `?plate=` asks for one plate only. */
  readonly plate = input<string>();

  private readonly api = inject(ImportsApi);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly form = viewChild(EstimateForm);

  private readonly stored = signal<DraftStore | null>(null);

  protected readonly store = this.stored.asReadonly();

  protected readonly isSaving = signal(false);

  private isSaved = false;

  protected readonly review = computed(() => this.stored()?.detail()?.review ?? null);

  protected readonly typed = computed(() => this.stored()?.draft().estimates ?? []);

  protected readonly back = computed(() => importLinks.review(this.importId()));

  /** The plates without figures of a slicer, and those you typed before. */
  protected readonly plates = computed<EstimatePlate[]>(() => {
    const asked = this.plate();
    const typedKeys = new Set(this.typed().map((one) => one.plate));

    return (this.review()?.plates ?? [])
      .filter((plate) =>
        asked ? plate.key === asked : !plate.after?.total_grams || typedKeys.has(plate.key),
      )
      .map((plate) => ({
        key: plate.key,
        title: plate.name ? `Plate ${plate.number}, ${plate.name}` : `Plate ${plate.number}`,
        colours: (plate.after ?? plate.before)?.channels ?? [],
      }));
  });

  /** Typed for a plate that the server can't find, so it refuses the whole file. */
  protected readonly lost = computed(() => {
    const review = this.review();

    if (!['plate_gone', 'invalid_input'].includes(review?.problem_code ?? '')) {
      return [];
    }

    const keys = new Set(review!.plates.map((plate) => plate.key));

    return this.typed().filter((estimate) => !keys.has(estimate.plate));
  });

  constructor() {
    effect((onCleanup) => {
      const importId = this.importId();
      const store = untracked(() => new DraftStore(this.api, importId));

      this.stored.set(store);
      onCleanup(() => store.destroy());
    });

    protectChanges(() =>
      !this.isSaved && this.form()?.isChanged() ? 'The estimates you typed aren’t saved.' : null,
    );
  }

  protected async save(): Promise<void> {
    const store = this.store();
    const read = this.form()?.read();

    if (!store || !read || this.isSaving()) {
      return;
    }

    const before = this.typed();
    const shown = new Set(this.plates().map((plate) => plate.key));
    const others = before.filter((one) => !shown.has(one.plate));

    this.isSaving.set(true);
    store.change({ estimates: [...others, ...read] }, true);

    const isStored = await store.flush();

    this.isSaving.set(false);

    // A notice means another device was first and nothing of this was kept.
    if (!isStored || store.notice()) {
      return;
    }

    this.isSaved = true;
    this.say(read, before);
    await this.router.navigateByUrl(this.back());
  }

  protected removeLost(): void {
    const lost = new Set(this.lost());

    this.store()?.change({ estimates: this.typed().filter((one) => !lost.has(one)) }, true);
  }

  private say(saved: readonly TypedEstimate[], before: readonly TypedEstimate[]): void {
    const hasUnknown = saved.some((estimate) =>
      estimate.channels?.some(
        (one) => one.grams === null && !estimate.not_used?.includes(one.channel),
      ),
    );
    const words = hasUnknown ? 'Estimates saved. A colour is still unknown.' : 'Estimates saved';
    const undo = this.undoFor(this.importId(), before);

    this.toasts.success(words, { action: { label: 'Undo', run: undo } });
  }

  /** Runs after this page is gone, so it holds only the services. */
  private undoFor(importId: string, before: readonly TypedEstimate[]): () => Promise<void> {
    const { api, toasts, router } = this;

    return async () => {
      try {
        const detail = await firstValueFrom(api.detail(importId));
        const body = {
          version: detail.version,
          changes: { estimates: [...before] } as typeof detail.draft,
          clear: [],
        };

        await firstValueFrom(api.changeDraft(importId, body, new RequestKey().keyFor(body)));
        await router.navigateByUrl(importLinks.review(importId));
      } catch (error) {
        toasts.error(`Couldn’t undo this. ${ApiProblem.from(error).detail}`);
      }
    };
  }
}
