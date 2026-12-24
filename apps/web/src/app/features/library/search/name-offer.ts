/**
 * "Find it faster next time?" (board G24.9): offers the words that found nothing as another name
 * of the model that was opened next. The model page (D2) places it.
 */
import { Component, inject, input, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { SaveActions } from '../../../core/saves/save-actions';
import { Icon } from '../../../shared/ui/icon/icon';

type NameOfferOut = components['schemas']['NameOffer'];

@Component({
  selector: 'app-name-offer',
  imports: [Icon],
  template: `
    @if (!isAnswered() && offer.data(); as found) {
      <section class="note">
        <app-icon name="search" />

        <div class="col g8 grow items-start">
          <p class="b">Find it faster next time?</p>

          <p class="m s">
            You first searched for “{{ found.text }}”. Add that as another name for
            {{ modelName() }}.
          </p>

          <div class="row g8">
            <button type="button" class="btn sm" (click)="add(found)">Add the name</button>

            <button type="button" class="btn quiet sm" (click)="decline(found)">No thanks</button>
          </div>
        </div>
      </section>
    }
  `,
  host: { class: 'block' },
})
export class NameOffer {
  readonly modelId = input.required<string>();

  readonly modelName = input.required<string>();

  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  /** The block goes at once; a refused save brings it back. */
  protected readonly isAnswered = signal(false);

  protected readonly offer = createResource({
    params: () => this.modelId(),
    load: (modelId) => this.api.get('/api/v1/library/name-offer', { query: { model_id: modelId } }),
  });

  protected add({ model_id, text }: NameOfferOut): void {
    let nameId: string | null = null;

    this.isAnswered.set(true);

    void this.saves.run({
      doing: `adding “${text}” as a name`,
      notDone: 'The name isn’t added.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/library/other-names', {
          body: { model_id, name: text },
          idempotencyKey,
        }),
      refused: () => this.isAnswered.set(false),
      done: (result) => {
        nameId = result?.id ?? null;

        const added = nameId;

        return {
          text: 'Name added',
          undo: added
            ? {
                doing: `removing the name “${text}”`,
                notDone: 'Couldn’t undo this.',
                send: (idempotencyKey) =>
                  this.api.delete('/api/v1/library/other-names/{name_id}', {
                    path: { name_id: added },
                    idempotencyKey,
                  }),
                done: () => undefined,
              }
            : undefined,
        };
      },
    });
  }

  protected decline({ model_id, text }: NameOfferOut): void {
    this.isAnswered.set(true);

    void this.saves.run({
      doing: 'saving your choice',
      notDone: 'Your choice isn’t saved.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/library/name-offer/decline', {
          body: { model_id, text },
          idempotencyKey,
        }),
      refused: () => this.isAnswered.set(false),
      done: () => undefined,
    });
  }
}
