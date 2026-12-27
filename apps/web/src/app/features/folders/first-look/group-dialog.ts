/** "What are these files?" (B92, B93) and "Change" on a clear group. */
import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { Observable } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';
import { ClosedForm, PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceProblem,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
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

/** What was chosen in a dialog that closed before it was known to be saved. */
export interface KeptChoice {
  group: Group;
  name: string;
  files: FileChoice[];
  joinWith: string;

  /** The name of the model in `joinWith`: later it may not be on the page any more. */
  joinName: string;
}

export interface GroupDialogData {
  group: Group;
  /** Models of this first look that it can be joined with. */
  others: { key: string; name: string }[];

  /** The version to save against, once the choices before this one are saved. */
  readVersion: () => Promise<number>;

  send: (choice: GroupChoice, version: number, idempotencyKey: string) => Observable<unknown>;

  /** What an earlier dialog for this group left behind. */
  left: ClosedForm<KeptChoice, unknown> | null;

  keptId: string;

  /** "Open again", once this dialog is gone. */
  reopen: () => void;

  /** It was saved after the dialog had closed. */
  saved: () => void;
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

        @if (others.length > 0) {
          <label class="field">
            <span class="lab">Join with another model</span>

            <span class="input">
              <select (change)="joinWith.set($any($event.target).value)">
                <option value="" [selected]="!joinWith()">Keep it on its own</option>

                @for (other of others; track other.key) {
                  <option [value]="other.key" [selected]="joinWith() === other.key">
                    {{ other.name }}
                  </option>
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

  private readonly toasts = inject(Toasts);

  /** Sent, and without a result yet. */
  private underway: TrackedSave<unknown> | null = null;

  private isGone = false;

  protected readonly problem = signal<SurfaceProblem | null>(null);

  protected readonly isLocked = signal(false);

  /** The save that got no answer yet. */
  protected readonly waiting = signal<TrackedSave<unknown> | null>(null);

  protected readonly words = ROLE_WORDS;

  protected readonly needsPartName = needsPartName;

  protected readonly name = signal(this.data.left?.contents.name ?? this.data.group.name);

  protected readonly files = signal(this.data.left?.contents.files ?? fileChoices(this.data.group));

  protected readonly joinWith = signal(this.data.left?.contents.joinWith ?? '');

  protected readonly others = withKept(this.data.others, this.data.left?.contents ?? null);

  private readonly initial = JSON.stringify([
    this.data.group.name,
    fileChoices(this.data.group),
    '',
  ]);

  protected readonly unsaved = computed(() => {
    const now = JSON.stringify([this.name(), this.files(), this.joinWith()]);
    // What was opened again always counts as changed.
    const isChanged = this.data.left !== null || now !== this.initial;

    // Without an answer, closing asks nothing.
    return this.waiting() || !isChanged
      ? null
      : `Your choices for ${this.data.group.name} aren’t saved.`;
  });

  constructor() {
    inject(DestroyRef).onDestroy(() => {
      this.isGone = true;

      if (this.underway) {
        this.keep(this.underway, null);
      }
    });

    const { left } = this.data;

    if (left?.problem) {
      this.problem.set({ title: 'Your choice isn’t saved.', text: left.problem.detail });
    } else if (left?.save) {
      this.underway = left.save;
      this.isLocked.set(true);
      void this.follow(left.save, null);
    }
  }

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
      // Nothing was sent.
      if (this.isGone) {
        this.keep(null, ApiProblem.from(error));
      } else {
        this.notSaved(ApiProblem.from(error));
      }

      return;
    }

    const save = this.pending.start<unknown>({
      send: (key) => this.data.send(choice, version, key),
    });

    if (this.isGone) {
      this.keep(save, null);
    } else {
      this.underway = save;
    }

    await this.follow(save, await save.send());
  }

  /** `end` is null without an answer so far. */
  private async follow(save: TrackedSave<unknown>, end: SaveEnd<unknown> | null): Promise<void> {
    if (!end && !this.isGone) {
      this.surface.setSaving(false);
      this.waiting.set(save);
      this.problem.set({ title: 'No answer. It may have worked.', tone: 'no-answer' });
    }

    end ??= await save.ended;

    // Gone: `PendingSaves` goes on with it and says how it ended.
    if (this.isGone) {
      return;
    }

    this.underway = null;
    this.waiting.set(null);

    if (end.kind === 'refused' || end.kind === 'closed') {
      this.notSaved(end.problem);
      return;
    }

    this.surface.setSaving(false);
    this.surface.close();
  }

  private keep(save: TrackedSave<unknown> | null, problem: ApiProblem | null): void {
    const { group, keptId, reopen, saved } = this.data;

    this.pending.keep<KeptChoice, unknown>({
      id: keptId,
      name: `your choice for ${group.name}`,
      title: group.name,
      about: 'What are these files?',
      reopen,
      contents: {
        group,
        name: this.name(),
        files: this.files(),
        joinWith: this.joinWith(),
        joinName: this.others.find((other) => other.key === this.joinWith())?.name ?? '',
      },
      save,
      problem,
      saved: () => {
        saved();
        this.toasts.success(`Your choice for ${group.name} is saved`);
      },
      released: () => undefined,
    });
  }

  private notSaved(problem: ApiProblem): void {
    this.surface.setSaving(false);
    this.isLocked.set(false);
    this.problem.set({ title: 'Your choice isn’t saved.', text: problem.detail });
  }
}

/** The models on the page now, and the one chosen earlier when it isn't among them. */
function withKept(
  others: GroupDialogData['others'],
  kept: KeptChoice | null,
): GroupDialogData['others'] {
  if (!kept?.joinWith || others.some((other) => other.key === kept.joinWith)) {
    return others;
  }

  return [...others, { key: kept.joinWith, name: kept.joinName }];
}
