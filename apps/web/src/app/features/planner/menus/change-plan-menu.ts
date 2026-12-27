/** "Change plan" (boards K25, K26.1 and K50.1). A phone shows it as a sheet by itself. */
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { firstValueFrom, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { Surfaces, openMenu, type MenuEntry } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { spoolName } from '../plates/plate-row';
import { gramsUp } from '../plates/whole-grams';
import { plannerLinks } from '../data/planner-links';
import { ProjectChanges } from '../data/project-changes';
import { ConfirmDialog, type ConfirmQuestion } from '../messages/confirm-dialog';
import { DraftChanges } from '../messages/draft-changes';

type RemovePreview = components['schemas']['RemovePlanPreview'];

/** "Black A and White stay in use." Null: none of the plan's spools is. */
function stillInUse(preview: RemovePreview): string | null {
  const names = preview.still_in_use.map(spoolName);

  if (names.length === 0) {
    return null;
  }

  const last = names.pop()!;

  return names.length === 0
    ? `${last} stays in use.`
    : `${names.join(', ')} and ${last} stay in use.`;
}

/** What the question before "Remove this plan" says (boards K27.7 and K27.31). */
export function removeQuestion(preview: RemovePreview): string[] {
  const count = preview.freed.length;
  const freed =
    count > 0
      ? `${gramsUp(preview.freed_g)} on ${count} ${count === 1 ? 'spool' : 'spools'} becomes free.`
      : null;
  const kept =
    preview.kept_for.length > 0
      ? `${gramsUp(preview.kept_g)} stays reserved for ${preview.kept_for.join(' and ')}.`
      : null;

  return [
    freed,
    stillInUse(preview),
    kept,
    'Your projects stay open. Filamentry never stops a print.',
  ].filter((sentence): sentence is string => sentence !== null);
}

export function removedText(preview: RemovePreview): string {
  const inUse = stillInUse(preview);

  return inUse
    ? `Plan removed. Nothing is reserved for plates that haven’t started. ${inUse}`
    : 'Plan removed. What was reserved for plates that haven’t started is free.';
}

@Injectable({ providedIn: 'root' })
export class ChangePlanMenu {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly saves = inject(SaveActions);

  private readonly router = inject(Router);

  private readonly connection = inject(Connection);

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
    const unavailable = this.connection.isOffline() ? 'Needs a connection' : undefined;

    return [
      { text: 'What to print', icon: 'parts', link: plannerLinks.whatToPrint, unavailable },
      { text: 'Hours and rules', icon: 'clock', link: plannerLinks.rules, unavailable },
      { text: 'Fastest or quieter nights', icon: 'moon', link: plannerLinks.nights, unavailable },
      { text: 'What can I start now?', icon: 'q', link: plannerLinks.startNow },
      { text: 'All projects', icon: 'folder', link: plannerLinks.projects },
      'separator',
      {
        text: 'Calculate again',
        icon: 'reset',
        unavailable,
        run: () => this.draft.calculate('calculated_again'),
      },
      { text: 'Earlier versions', icon: 'history', link: plannerLinks.versions },
      { text: 'Calendar file', link: plannerLinks.versions },
      'separator',
      {
        text: 'Remove this plan',
        icon: 'x',
        danger: true,
        unavailable,
        run: () => void this.remove(origin),
      },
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

        return { text: removedText(preview) };
      },
    });
  }
}
