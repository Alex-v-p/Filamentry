import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';

import { ApiClient } from '../../core/api/api-client';
import { SaveActions } from '../../core/saves/save-actions';
import { Connection } from '../../core/shell/connection';
import { MenuEntry, Surfaces, openMenu } from '../../shared/ui/surface';
import { Toasts } from '../../shared/ui/toast';
import { plannerLinks } from '../planner/data/planner-links';
import { ProjectChanges } from '../planner/data/project-changes';
import type { PlanItem } from '../planner/data/read-projects';
import { StopProject, type StopProjectData } from './stop-project';
import type { ProjectStopped } from './stop-words';
import { stoppedMessage } from './stop-words';

/**
 * The menu of a project, the same everywhere (boards K26.20, K52.4 and K54.5), and what it does.
 * "What to print", "Set a deadline", "Print this one first", "Earlier versions" and "Build another
 * one" join it with the pages they lead to.
 */
@Injectable({ providedIn: 'root' })
export class ProjectMenu {
  private readonly api = inject(ApiClient);

  private readonly changes = inject(ProjectChanges);

  private readonly connection = inject(Connection);

  private readonly router = inject(Router);

  private readonly saves = inject(SaveActions);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  open(item: PlanItem, origin: HTMLElement): void {
    const name = nameOf(item);
    const entries = item.state === 'open' ? this.whileOpen(item, origin) : this.whenClosed(item);

    openMenu(this.surfaces, { title: `Options for ${name}`, heading: name, origin, entries });
  }

  private whileOpen(item: PlanItem, origin: HTMLElement): MenuEntry[] {
    const stop: MenuEntry = {
      text: 'Stop this project',
      hint: 'Finished pieces and history stay',
      icon: 'folder',
      unavailable: this.offlineReason(),
      run: () => this.askToStop(item, origin),
    };

    return [...modelEntry(item, 'See what’s left'), stop];
  }

  private whenClosed(item: PlanItem): MenuEntry[] {
    const openAgain: MenuEntry = {
      text: 'Open again',
      icon: 'reset',
      unavailable: whyNotOpenedAgain(item) ?? this.offlineReason(),
      run: () => this.openAgain(item),
    };

    return [...modelEntry(item, 'Show the pieces'), openAgain];
  }

  private offlineReason(): string | undefined {
    return this.connection.isOffline() ? 'Needs a connection' : undefined;
  }

  private askToStop(item: PlanItem, origin?: HTMLElement): void {
    const name = nameOf(item);
    const path = { project_id: item.project_id };

    this.api.get('/api/v1/planner/items/{project_id}/stop', { path }).subscribe({
      next: (preview) => {
        this.surfaces.open<StopProject, StopProjectData>(StopProject, {
          kind: 'dialog',
          title: `Stop ${name}?`,
          origin,
          width: 400,
          ignoreOutsideClick: true,
          data: {
            projectId: item.project_id,
            name,
            preview,
            stopped: (answer) => this.stopped(item, answer),
            reopen: () => this.askToStop(item),
          },
        });
      },
      error: () => {
        // It can have been stopped on another device.
        this.changes.changed();
        this.toasts.error(`Couldn’t read what stopping ${name} does. Nothing was stopped.`);
      },
    });
  }

  private stopped(item: PlanItem, answer: ProjectStopped | null): void {
    const name = nameOf(item);

    this.changes.changed();

    this.toasts.success(stoppedMessage(name, answer), {
      action: answer?.can_undo
        ? { label: 'Undo', run: () => this.undoStop(item, answer.version) }
        : undefined,
    });
  }

  private undoStop(item: PlanItem, version: number): void {
    const notDone = 'Couldn’t undo this.';

    void this.saves.run({
      doing: `undoing the stop of ${nameOf(item)}`,
      subject: item.project_id,
      notDone,
      send: (idempotencyKey) => this.sendOpen(item, version, idempotencyKey),
      done: () => this.changes.changed(),
      refused: (problem) => this.changes.refused(problem, notDone, item.project_id),
    });
  }

  private openAgain(item: PlanItem): void {
    const name = nameOf(item);
    const notDone = `${name} isn’t opened again.`;

    void this.saves.run({
      doing: `opening ${name} again`,
      subject: item.project_id,
      notDone,
      send: (idempotencyKey) => this.sendOpen(item, item.version, idempotencyKey),
      done: () => {
        this.changes.changed();

        // It stands under Open now. Whoever went to another page meanwhile stays there.
        if (this.router.url.split('?')[0] === plannerLinks.projects) {
          void this.router.navigateByUrl(plannerLinks.projects);
        }

        return { text: `${name} is open again, not planned yet` };
      },
      refused: (problem) => this.changes.refused(problem, notDone, item.project_id),
    });
  }

  private sendOpen(item: PlanItem, version: number, idempotencyKey: string) {
    return this.api.post('/api/v1/planner/items/{project_id}/open', {
      path: { project_id: item.project_id },
      body: { version },
      idempotencyKey,
    });
  }
}

function nameOf(item: PlanItem): string {
  return item.model_name ?? 'Unknown model';
}

/** A project has one part for now, so its pieces are on the page of its model. */
function modelEntry(item: PlanItem, text: string): MenuEntry[] {
  return item.model_name
    ? [{ text, icon: 'parts', link: plannerLinks.model(item.model_id) }, 'separator']
    : [];
}

function whyNotOpenedAgain(item: PlanItem): string | undefined {
  if (item.state === 'finished') {
    return 'Only for a stopped project';
  }

  return item.model_name ? undefined : 'Its model was deleted';
}
