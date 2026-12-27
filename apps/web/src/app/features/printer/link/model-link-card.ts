/**
 * "Yes, link it", "Choose another", "It's not in my library", and the linked model (D6, "Which model
 * is this?").
 */
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { printerLinks } from '../printer-links';
import { attemptName } from '../prints/print-words';
import { Candidate, candidateSentence } from './candidate-words';
import { ModelLinking } from './model-linking';

type AttemptView = components['schemas']['AttemptView'];

@Component({
  selector: 'app-model-link-card',
  imports: [RouterLink],
  host: { class: 'block' },
  template: `
    <section class="panel col g12 p-4" aria-label="Model">
      <h2 class="t2">Model</h2>

      @if (linked(); as linked) {
        @if (print().model_id; as modelId) {
          <a class="link b self-start" [routerLink]="links.model(modelId)">{{ linked }}</a>
        } @else {
          <p class="b">{{ linked }}</p>
        }

        <div class="row g8 wrap">
          <a class="btn sm" [routerLink]="links.printModel(print().id)">Change</a>

          @if (canUnlink()) {
            <button
              type="button"
              class="btn sm quiet"
              [attr.aria-disabled]="isOff() || null"
              (click)="unlink()"
            >
              Unlink
            </button>
          }
        </div>
      } @else if (candidate(); as candidate) {
        @if (candidate.picture_file_id; as pictureId) {
          <img
            class="h-24 w-32 rounded-lg object-cover"
            alt=""
            [src]="'/api/v1/library/files/' + pictureId + '/thumbnail'"
          />
        }

        <p class="b">{{ candidate.model_name }}</p>
        <p class="s m">{{ sentence() }}</p>

        <div class="row g8 wrap">
          <button
            type="button"
            class="btn pri sm"
            [attr.aria-disabled]="isOff() || null"
            (click)="accept(candidate)"
          >
            Yes, link it
          </button>

          <a class="btn sm" [routerLink]="links.printModel(print().id)">Choose another</a>

          <button
            type="button"
            class="btn sm quiet"
            [attr.aria-disabled]="isOff() || null"
            (click)="notInLibrary()"
          >
            It’s not in my library
          </button>
        </div>
      } @else {
        <p class="m">Not linked to a model</p>
        <a class="btn sm self-start" [routerLink]="links.printModel(print().id)">Choose</a>
      }
    </section>
  `,
})
export class ModelLinkCard {
  readonly print = input.required<AttemptView>();

  /** The link changed: the page reads the print again. */
  readonly changed = output<void>();

  private readonly api = inject(ApiClient);

  private readonly linking = inject(ModelLinking);

  private readonly connection = inject(Connection);

  protected readonly links = printerLinks;

  private readonly isSaving = signal(false);

  protected readonly isOff = computed(() => this.isSaving() || this.connection.isOffline());

  protected readonly linked = computed(() => {
    const print = this.print();
    const content = print.contents[0];

    if (!content && !print.match?.plate_id) {
      return null;
    }

    return content?.model_name ?? 'Linked to a plate';
  });

  /** A print that was only logged for a part has no link to take back. */
  protected readonly canUnlink = computed(
    () => !!(this.print().match?.plate_id || this.print().planned_run_id),
  );

  /** Nothing is asked for a print that is linked, or that the owner said isn't in the library. */
  private readonly candidates = createResource({
    params: () => (this.linked() || this.print().match ? undefined : this.print().id),
    load: (attempt_id) =>
      this.api.get('/api/v1/printer/attempts/{attempt_id}/candidates', { path: { attempt_id } }),
  });

  protected readonly candidate = computed(() => this.candidates.data()?.items[0] ?? null);

  protected readonly sentence = computed(() => {
    const candidate = this.candidate();

    return candidate ? candidateSentence(candidate) : '';
  });

  protected accept(candidate: Candidate): void {
    void this.save(candidate.plate_id, candidate.model_name);
  }

  protected notInLibrary(): void {
    void this.save(null);
  }

  protected async unlink(): Promise<void> {
    if (this.isOff()) {
      return;
    }

    this.isSaving.set(true);
    await this.linking.unlink(this.print(), attemptName(this.print()), {
      ended: () => this.ended(),
      again: () => void this.unlink(),
    });
  }

  private async save(plateId: string | null, modelName?: string): Promise<void> {
    if (this.isOff()) {
      return;
    }

    const print = this.print();

    this.isSaving.set(true);
    await this.linking.link(
      { print, name: attemptName(print), plateId, modelName },
      { ended: () => this.ended(), again: () => void this.save(plateId, modelName) },
    );
  }

  private ended(): void {
    this.isSaving.set(false);
    this.changed.emit();
  }
}
