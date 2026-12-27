/** "What are these files?" (B92, B93) and "Change" on a clear group. */
import { Component, computed, inject, signal } from '@angular/core';
import { Observable } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { TrackedSave } from '../../../core/saves/tracked-save';

import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceProblem,
  injectSurface,
} from '../../../shared/ui/surface';
import type { Group, GroupChoice } from '../data/folder-types';
import { ROLE_WORDS } from '../data/folder-words';
import {
  FileChoice,
  changeFile,
  fileChoices,
  groupChoice,
  leaveAllOut,
  needsPartName,
} from './group-words';

export interface GroupDialogData {
  group: Group;
  /** Models of this first look that it can be joined with. */
  others: { key: string; name: string }[];

  /** The version to save against, once the choices before this one are saved. */
  readVersion: () => Promise<number>;

  send: (choice: GroupChoice, version: number, idempotencyKey: string) => Observable<unknown>;
}

@Component({
  selector: 'app-group-dialog',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="unsaved()" [problem]="problem()">
      <fieldset class="col g16 min-w-0" [disabled]="isLocked()">
        <label class="field">
          <span class="lab">Name of the model</span>

          <span class="input">
            <input
              type="text"
              maxlength="120"
              [value]="name()"
              (input)="name.set($any($event.target).value)"
            />
          </span>
        </label>

        @for (file of files(); track file.path; let index = $index) {
          <div class="col g8 border-t border-line pt-3">
            <p class="b [overflow-wrap:anywhere]">{{ file.fileName }}</p>

            <label class="field">
              <span class="lab">What is it?</span>

              <span class="input">
                <select (change)="set(index, { role: $any($event.target).value })">
                  @for (role of file.roles; track role) {
                    <option [value]="role" [selected]="file.role === role">
                      {{ words[role] }}
                    </option>
                  }
                </select>
              </span>
            </label>

            @if (needsPartName(file.role)) {
              <label class="field">
                <span class="lab">Name of the part</span>

                <span class="input">
                  <input
                    type="text"
                    maxlength="120"
                    [value]="file.partName"
                    (input)="set(index, { partName: $any($event.target).value })"
                  />
                </span>
              </label>
            }
          </div>
        }

        @if (data.others.length > 0) {
          <label class="field">
            <span class="lab">Join with another model</span>

            <span class="input">
              <select (change)="joinWith.set($any($event.target).value)">
                <option value="">Keep it on its own</option>

                @for (other of data.others; track other.key) {
                  <option [value]="other.key">{{ other.name }}</option>
                }
              </select>
            </span>
          </label>
        }

        <button type="button" class="btn sm quiet self-start" (click)="leaveOut()">
          Leave all of them out
        </button>
      </fieldset>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        {{ waiting() ? 'Close' : 'Decide later' }}
      </button>

      @if (waiting()) {
        <button surfaceMain type="button" class="btn pri" (click)="checkAgain()">
          Check again
        </button>
      } @else {
        <button surfaceMain type="button" class="btn pri" [disabled]="isLocked()" (click)="done()">
          Done
        </button>
      }
    </app-surface-frame>
  `,
})
export class GroupDialog {
  protected readonly surface = injectSurface<GroupDialogData, void>();

  protected readonly data = this.surface.data;

  private readonly pending = inject(PendingSaves);

  protected readonly problem = signal<SurfaceProblem | null>(null);

  protected readonly isLocked = signal(false);

  /** The save that got no answer yet. */
  protected readonly waiting = signal<TrackedSave<unknown> | null>(null);

  protected readonly words = ROLE_WORDS;

  protected readonly needsPartName = needsPartName;

  protected readonly name = signal(this.data.group.name);

  protected readonly files = signal(fileChoices(this.data.group));

  protected readonly joinWith = signal('');

  private readonly initial = JSON.stringify([this.name(), this.files(), '']);

  protected readonly unsaved = computed(() =>
    // Without an answer, closing asks nothing.
    this.waiting() || JSON.stringify([this.name(), this.files(), this.joinWith()]) === this.initial
      ? null
      : `Your choices for ${this.data.group.name} aren’t saved.`,
  );

  protected set(index: number, change: Partial<FileChoice>): void {
    this.files.update((files) => changeFile(files, index, change));
  }

  protected leaveOut(): void {
    void this.save(leaveAllOut(this.data.group));
  }

  protected done(): void {
    void this.save(groupChoice(this.data.group, this.name(), this.files(), this.joinWith()));
  }

  protected checkAgain(): void {
    void this.pending.lookUp(this.waiting()!);
  }

  /** Closes only when it is saved; otherwise the reason stands above the buttons. */
  private async save(choice: GroupChoice): Promise<void> {
    if (this.isLocked()) {
      return;
    }

    this.isLocked.set(true);
    this.problem.set(null);
    this.surface.setSaving(true);

    let version: number;

    try {
      version = await this.data.readVersion();
    } catch (error) {
      this.notSaved(ApiProblem.from(error));
      return;
    }

    const save = this.pending.start<unknown>({
      send: (key) => this.data.send(choice, version, key),
    });
    let end = await save.send();

    if (!end) {
      this.surface.setSaving(false);
      this.waiting.set(save);
      this.problem.set({ title: 'No answer. It may have worked.', tone: 'no-answer' });
      end = await save.ended;
      this.waiting.set(null);
    }

    if (end.kind === 'refused' || end.kind === 'closed') {
      this.notSaved(end.problem);
      return;
    }

    this.surface.setSaving(false);
    this.surface.close();
  }

  private notSaved(problem: ApiProblem): void {
    this.surface.setSaving(false);
    this.isLocked.set(false);
    this.problem.set({ title: 'Your choice isn’t saved.', text: problem.detail });
  }
}
