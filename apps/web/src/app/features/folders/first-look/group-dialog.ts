/** "What are these files?" (B92, B93) and "Change" on a clear group. */
import { Component, computed, signal } from '@angular/core';

import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  injectSurface,
} from '../../../shared/ui/surface';
import type { Group, GroupChoice } from '../data/folder-types';
import { ROLE_WORDS } from '../data/folder-words';
import { FileChoice, fileChoices, groupChoice, leaveAllOut, needsPartName } from './group-words';

export interface GroupDialogData {
  group: Group;
  /** Models of this first look that it can be joined with. */
  others: { key: string; name: string }[];
}

@Component({
  selector: 'app-group-dialog',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="unsaved()">
      <div class="col g16">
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
      </div>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        Decide later
      </button>

      <button surfaceMain type="button" class="btn pri" (click)="done()">Done</button>
    </app-surface-frame>
  `,
})
export class GroupDialog {
  protected readonly surface = injectSurface<GroupDialogData, GroupChoice>();

  protected readonly data = this.surface.data;

  protected readonly words = ROLE_WORDS;

  protected readonly needsPartName = needsPartName;

  protected readonly name = signal(this.data.group.name);

  protected readonly files = signal(fileChoices(this.data.group));

  protected readonly joinWith = signal('');

  private readonly initial = JSON.stringify([this.name(), this.files(), '']);

  protected readonly unsaved = computed(() =>
    JSON.stringify([this.name(), this.files(), this.joinWith()]) === this.initial
      ? null
      : `Your choices for ${this.data.group.name} aren’t saved.`,
  );

  protected set(index: number, change: Partial<FileChoice>): void {
    this.files.update((files) =>
      files.map((file, at) => (at === index ? { ...file, ...change } : file)),
    );
  }

  protected leaveOut(): void {
    this.surface.close(leaveAllOut(this.data.group));
  }

  protected done(): void {
    this.surface.close(groupChoice(this.data.group, this.name(), this.files(), this.joinWith()));
  }
}
