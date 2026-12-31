/** `/add/:importId/details`: name the model with several parts and add it (D10, Q3). */
import { Component, computed, inject, input, linkedSignal, signal } from '@angular/core';
import { focusAfterRefusal } from '../fields/focus-answer';
import { RouterLink } from '@angular/router';

import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { OutcomeBlock } from '../../../shared/figures/outcome-block';
import { Button } from '../../../shared/ui/button/button';
import { RadioField } from '../../../shared/ui/forms';
import { countWords } from '../../models/parts/part-words';
import type { ImportDetail } from '../data/import-types';
import { TagPicker } from '../fields/tag-picker';
import { AddToLibrary } from '../review/add-to-library';
import { DraftNotes } from './draft-notes';
import { injectImportDraft } from './import-draft';

@Component({
  selector: 'app-import-details-page',
  imports: [Button, DraftNotes, OutcomeBlock, RadioField, RouterLink, TagPicker],
  host: { class: 'col g20' },
  template: `
    @let item = store()?.detail();

    @if (!item) {
      @if (store()?.problem(); as problem) {
        <p role="alert">This file didn’t load. {{ problem.detail }}</p>

        <button appButton class="self-start" (click)="store()!.load()">Try again</button>
      } @else {
        <p class="s m" role="status">Loading</p>
      }
    } @else if (item.status === 'added' || item.status === 'discarded' || !item.review) {
      <h1 class="t1" data-page-title>There is nothing to name here</h1>

      <a class="btn self-start" [routerLink]="['/add', item.id]">Go back to the file</a>
    } @else {
      <div class="col g4">
        <h1 class="t1" data-page-title>Name it</h1>

        <p class="s m [overflow-wrap:anywhere]">{{ item.file_name }}, {{ partWords() }}</p>
      </div>

      <app-draft-notes [store]="store()!" />

      <div class="col g12 max-w-xl" (focusout)="store()!.flush()">
        <label class="field">
          <span class="lab">Name</span>

          <span class="input">
            <input
              type="text"
              maxlength="500"
              [value]="valueOf(item, 'name')"
              (input)="store()!.change({ name: $any($event.target).value })"
            />
          </span>
        </label>

        <label class="field">
          <span class="lab">Collection (optional)</span>

          <span class="input">
            <input
              type="text"
              maxlength="500"
              [value]="valueOf(item, 'collection')"
              (input)="store()!.change({ collection: $any($event.target).value })"
            />
          </span>
        </label>

        <app-tag-picker
          [tags]="store()!.draft().tags ?? []"
          [suggested]="item.filled_in.suggested_tags"
          (changed)="store()!.change({ tags: $event }, true)"
        />
      </div>

      @if (item.review.plates.length > 0) {
        <section class="col g12">
          <h2 class="t2">Plates</h2>

          <app-outcome-block [plates]="item.review.plates" />
        </section>
      }

      @if (hasSeveralParts()) {
        <app-radio-field
          label="And then"
          [choices]="planChoices"
          [value]="planPrints()"
          (valueChange)="planPrints.set($event ?? false)"
        />
      }

      @if (waiting()) {
        <p class="s" role="status" tabindex="-1" data-add-reason>{{ waiting() }}</p>
      }

      @if (problem()) {
        <p class="err-t" role="alert">{{ problem() }}</p>
      }

      <div class="row wrap g8">
        <a class="btn" [routerLink]="['/add', item.id, 'parts']">Back</a>

        <button appButton kind="primary" [attr.aria-disabled]="!canAdd() || null" (click)="add()">
          {{ isAdding() ? 'Adding' : 'Add to library' }}
        </button>
      </div>
    }
  `,
})
export class DetailsPage {
  /** From the address. */
  readonly importId = input.required<string>();

  private readonly adding = inject(AddToLibrary);

  private readonly key = new RequestKey();

  protected readonly store = injectImportDraft(this.importId);

  private readonly focusAnswer = focusAfterRefusal();
  protected readonly isAdding = signal(false);

  protected readonly planChoices = [
    { value: true, text: 'Add it and plan the prints' },
    { value: false, text: 'Only add it to the library' },
  ];

  protected readonly hasSeveralParts = computed(() => {
    const draft = this.store()?.draft();

    return !draft?.one_part && (draft?.parts?.length ?? 0) > 1;
  });

  /** Planning is preselected only when every plate has figures that can be planned (D10). */
  private readonly canPlanAll = computed(() => {
    const plates = this.store()?.detail()?.review?.plates ?? [];

    return plates.length > 0 && plates.every((plate) => plate.after?.state === 'current');
  });

  protected readonly planPrints = linkedSignal(() => this.canPlanAll());

  protected readonly problem = signal('');

  protected readonly partWords = computed(() => {
    const store = this.store();
    const parts = store?.draft().parts ?? [];

    if (store?.draft().one_part || parts.length === 0) {
      return 'one part';
    }

    const pieces = parts
      .filter((part) => (part.kind ?? 'needed') === 'needed')
      .reduce((sum, part) => sum + (part.quantity ?? 1), 0);

    return `${countWords(parts.length, 'part')}, ${countWords(pieces, 'piece')} needed`;
  });

  protected readonly canAdd = computed(
    () =>
      (!!this.store()?.detail()?.review?.can_save || !!this.store()?.hasUnsaved()) &&
      !this.isAdding(),
  );

  protected readonly waiting = computed(() => {
    const review = this.store()?.detail()?.review;

    if (!review || review.can_save) {
      return '';
    }

    const need = review.waiting_for[0];
    const action =
      need === 'plate_contents'
        ? 'Choose what is on the plate'
        : need === 'reading'
          ? 'Wait for the file to finish reading'
          : 'Check ' + (need?.replaceAll('_', ' ') || 'the file details');
    return action + ' for ' + this.store()?.detail()?.file_name + '.';
  });

  protected valueOf(detail: ImportDetail, field: 'name' | 'collection'): string {
    return this.store()?.draft()[field] ?? detail.filled_in[field] ?? '';
  }

  protected async add(): Promise<void> {
    const store = this.store();

    if (!store || this.isAdding()) return;
    if (!(await store.flush()) || !this.canAdd()) {
      this.focusAnswer();
      return;
    }

    const detail = store.detail()!;
    const review = detail.review!;
    const request = { version: detail.version, outcomeKey: review.outcome_key };

    this.isAdding.set(true);
    this.problem.set('');

    try {
      await this.adding.add({
        importId: detail.id,
        name: this.valueOf(detail, 'name') || detail.file_name,
        ...request,
        key: this.key.keyFor(request),
        planPrints: this.hasSeveralParts() && this.planPrints(),
      });
    } catch (error) {
      const refused = ApiProblem.from(error);

      this.problem.set(
        refused.isConnectionProblem
          ? 'No answer. It may have worked. Press Add to library again to find out.'
          : `It isn’t added. ${refused.detail}`,
      );

      if (!refused.isConnectionProblem) {
        this.key.reset();
        store.load();
      }
    } finally {
      this.isAdding.set(false);
    }
  }
}
