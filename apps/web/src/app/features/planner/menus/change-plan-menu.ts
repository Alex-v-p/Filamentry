/** "Change plan" (boards K25, K26.1 and K50.1). A phone shows it as a sheet by itself. */
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { firstValueFrom, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { formatGrams } from '../../../core/format/grams';
import { Surfaces, openMenu, type MenuEntry } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { plannerLinks } from '../data/planner-links';
import { ProjectChanges } from '../data/project-changes';
import { ConfirmDialog, type ConfirmQuestion } from '../messages/confirm-dialog';
import { DraftChanges } from '../messages/draft-changes';

type RemovePreview = components['schemas']['RemovePlanPreview'];

/** What the question before "Remove this plan" says (boards K27.7 and K27.31). */
export function removeQuestion(preview: RemovePreview): string[] {
  const freed = `${formatGrams(preview.freed_g, 0)} on ${preview.freed.length} spools becomes free.`;
  const kept =
    preview.kept_for.length > 0
      ? `${formatGrams(preview.kept_g, 0)} stays reserved for ${preview.kept_for.join(' and ')}.`
      : null;

  return [freed, kept, 'Your projects stay open. Filamentry never stops a print.'].filter(
    (sentence): sentence is string => sentence !== null,
  );
}

@Injectable({ providedIn: 'root' })
export class ChangePlanMenu {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly saves = inject(SaveActions);

  private readonly router = inject(Router);

  private readonly draft = inject(DraftChanges);

  private readonly changes = inject(ProjectChanges);

  open(origin: HTMLElement): void {
    openMenu(this.surfaces, {
      title: 'Change plan',
      origin,
      entries: this.entries(origin),
    });
  }

  entries(origin: HTMLElement): MenuEntry[] {
    return [
      { text: 'What to print', link: plannerLinks.whatToPrint },
      { text: 'Hours and rules', link: plannerLinks.rules },
      { text: 'Fastest or quieter nights', link: plannerLinks.nights },
      { text: 'What can I start now?', link: plannerLinks.startNow },
      { text: 'All projects', link: plannerLinks.projects },
      {
        text: 'Calculate again',
        run: () => this.draft.calculate('calculated_again'),
      },
      { text: 'Earlier versions', link: plannerLinks.versions },
      { text: 'Calendar file', link: plannerLinks.versions },
      { text: 'Remove this plan', danger: true, run: () => void this.remove(origin) },
    ];
  }

  private async remove(origin: HTMLElement): Promise<void> {
    let preview: RemovePreview;

    try {
      preview = await firstValueFrom(this.api.get('/api/v1/planner/plan/remove'));
    } catch {
      this.toasts.error('Nothing was removed. The plan didn’t load.');
      return;
    }

    const ok = await this.surfaces.open<ConfirmDialog, ConfirmQuestion, boolean>(ConfirmDialog, {
      kind: 'dialog',
      title: 'Remove this plan?',
      origin,
      data: {
        sentences: removeQuestion(preview),
        confirm: 'Remove plan',
        cancel: 'Keep plan',
        danger: true,
      },
    }).closed;

    if (!ok) {
      return;
    }

    void this.saves.run({
      doing: 'removing the plan',
      notDone: 'Nothing was removed.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/plan/remove', {
          body: { plan_id: preview.plan_id },
          idempotencyKey,
        }),
      readStored: () => of(null as never),
      done: () => {
        this.changes.changed();
        void this.router.navigateByUrl(plannerLinks.plan);

        return { text: 'Plan removed. What was reserved for plates that haven’t started is free.' };
      },
    });
  }
}
