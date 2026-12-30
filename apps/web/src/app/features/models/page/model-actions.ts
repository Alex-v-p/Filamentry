/** What the header and its "More" menu do to the model. */
import { DOCUMENT } from '@angular/common';
import { Injectable, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { readItemAnswers } from '../../../core/saves/item-answers';
import { SaveAction, SaveActions } from '../../../core/saves/save-actions';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { Clipboard } from '../../../shared/ui/feedback';
import { Toasts } from '../../../shared/ui/toast';
import { modelLinks } from '../data/model-links';
import { ModelSaves } from '../data/model-saves';
import { plannerLinks } from '../../planner/data/planner-links';
import { ModelStore } from '../data/model-store';
import type { ModelHead } from '../data/model-types';

@Injectable()
export class ModelActions {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  private readonly saves = inject(ModelSaves);

  private readonly store = inject(ModelStore);

  private readonly toasts = inject(Toasts);

  private readonly clipboard = inject(Clipboard);

  private readonly results = inject(PrintResultForms);
  private readonly messages = inject(SavedMessages);
  private readonly startedHere = signal<{ model: string; id: string; revision: number } | null>(
    null,
  );
  readonly activePrints = computed(() => {
    const running =
      (
        this.store.data() as
          | { active_manual?: import('../../../shared/prints/result-form/api-types').AttemptView[] }
          | undefined
      )?.active_manual ?? [];
    const local = this.active();
    return local ? [local, ...running.filter((one) => one.id !== local.id)] : running;
  });
  readonly active = computed(() => {
    const started = this.startedHere();
    const print = this.messages.lastSaved();
    return started &&
      started.revision === this.messages.revision() &&
      started.model === this.store.modelId() &&
      print?.id === started.id &&
      print.state === 'running'
      ? print
      : null;
  });

  private readonly document = inject(DOCUMENT);

  private readonly reload = () => this.store.reload();

  private readonly router = inject(Router);

  private openPlanner(): void {
    void this.router.navigateByUrl(plannerLinks.plan);
  }

  /** The star turns at once. */
  setFavourite(model: ModelHead, favourite: boolean, about: HTMLElement): void {
    void this.saves.run(
      {
        doing: `the star of ${model.name}`,
        notDone: 'The star wasn’t saved.',
        about,
        done: favourite ? 'Added to favourites' : 'Removed from favourites',
        show: () => this.store.changeModel({ is_favourite: favourite }),
        send: (idempotencyKey) =>
          this.api.put('/api/v1/library/models/{model_id}/favourite', {
            path: { model_id: model.id },
            body: { favourite },
            idempotencyKey,
          }),
      },
      this.reload,
    );
  }

  archive(model: ModelHead, archived: boolean, about: HTMLElement): void {
    void this.actions.run(this.archiveAction(model, archived, about));
  }

  private archiveAction(
    model: ModelHead,
    archived: boolean,
    about: HTMLElement,
  ): SaveAction<unknown> {
    const doing = `${archived ? 'archiving' : 'putting back'} ${model.name}`;

    return {
      doing,
      notDone: archived ? `${model.name} isn’t archived.` : `${model.name} isn’t put back.`,
      about,
      send: (idempotencyKey) => {
        this.store.changeModel({ is_archived: archived });

        return this.api.post('/api/v1/catalogue/archive', {
          body: { model_ids: [model.id], archived },
          idempotencyKey,
        });
      },
      readStored: (result) => of(result),
      refused: this.reload,
      done: (result) => {
        const refusal = readItemAnswers(result)?.failed[0];

        this.reload();

        if (refusal) {
          const way =
            refusal.problem.code === 'planned'
              ? { label: 'Open plan', run: () => this.openPlanner() }
              : undefined;

          this.toasts.error(refusal.problem.detail, { about, subject: doing, action: way });
          return;
        }

        return {
          text: archived ? `${model.name} archived` : 'It’s in your library again',
          undo: this.archiveAction(model, !archived, about),
        };
      },
    };
  }

  async copyLink(model: ModelHead): Promise<void> {
    await this.copyAddress(new URL(modelLinks.model(model.id), this.document.baseURI).href);
  }

  async copyAddress(address: string): Promise<void> {
    if (await this.clipboard.write(address)) {
      this.toasts.success('Link copied');
    } else {
      // The browser only copies over https: the address is shown to copy by hand.
      this.document.defaultView?.prompt('Copy this address', address);
    }
  }

  /** `path` is a download of the library: the server names the file. */
  download(path: string): void {
    const link = this.document.createElement('a');

    link.href = path;
    link.download = '';
    link.click();
    this.toasts.success('Download started');
  }

  async logPrint(model: ModelHead, origin: HTMLElement): Promise<void> {
    const page = this.store.data();
    const revisionId = this.store.revisionId() && !page?.rev_missing ? page?.shown : null;
    const outcome = await this.results.open(
      {
        use: 'log',
        outsidePlan: true,
        about: { modelId: model.id, ...(revisionId ? { revisionId } : {}) },
      },
      origin,
    );
    if (outcome.kind === 'saved') {
      this.startedHere.set({
        model: model.id,
        id: outcome.printId,
        revision: this.messages.revision(),
      });
    }
    if (outcome.kind !== 'cancelled' && outcome.kind !== 'later') {
      this.reload();
    }
  }
}
