import { Component, computed, inject, input } from '@angular/core';

import { Button } from '../../shared/ui/button/button';
import { Note } from '../../shared/ui/feedback/note';
import { Surfaces } from '../../shared/ui/surface';
import {
  Backups,
  backupNote,
  countLine,
  restoredHeading,
  stoppedRestoreNote,
} from './backup-words';
import { GuideData, GuideDialog } from './guide-dialog';
import { GuideKind } from './guide-steps';

const DIALOG_TITLES: Record<GuideKind, string> = {
  backup: 'How to make a backup',
  restore: 'How to restore',
  'new-server': 'Restore on a new server',
};

/**
 * What is known about backups, and how to make or restore one. Both happen on the server only, so
 * the buttons here open instructions and nothing else.
 */
@Component({
  selector: 'app-backup-section',
  imports: [Button, Note],
  host: { class: 'col g12' },
  template: `
    <h2 class="t2" tabindex="-1">Backup</h2>

    @if (restored(); as heading) {
      <app-note icon="history" [heading]="heading" />
    }

    @if (stopped(); as restore) {
      <app-note kind="warn" [heading]="restore.heading" [body]="restore.body">
        <button noteAction appButton small (click)="openRestore($event)">How to restore</button>
      </app-note>
    }

    @if (note(); as said) {
      <app-note [kind]="said.kind" [icon]="said.icon" [heading]="said.heading" [body]="said.body">
        @if (said.offersHowTo && !noBackup()) {
          <button noteAction appButton small (click)="open('backup', $event)">
            How to make a backup
          </button>
        }
      </app-note>
    }

    @if (count()) {
      <p class="s m">{{ count() }}</p>
    }

    @if (noBackup()) {
      <p class="s m">Not in any backup yet</p>
    }

    <div class="row g12 wrap">
      @if (noBackup() || !note()?.offersHowTo) {
        <button appButton (click)="open('backup', $event)">How to make a backup</button>
      }

      <button appButton (click)="openRestore($event)">How to restore</button>
    </div>
  `,
})
export class BackupSection {
  readonly backups = input.required<Backups>();

  readonly nowMs = input.required<number>();

  private readonly surfaces = inject(Surfaces);

  protected readonly noBackup = computed(
    () => !this.backups().last_good && this.backups().can_read_folder,
  );

  protected readonly note = computed(() => backupNote(this.backups(), this.nowMs()));

  protected readonly restored = computed(() => restoredHeading(this.backups(), this.nowMs()));

  protected readonly stopped = computed(() => stoppedRestoreNote(this.backups(), this.nowMs()));

  protected readonly count = computed(() => countLine(this.backups()));

  /** Without a backup on this server, the steps for a new or broken one. */
  protected openRestore(event: Event): void {
    this.open(this.backups().choices.length > 0 ? 'restore' : 'new-server', event);
  }

  protected open(kind: GuideKind, event: Event): void {
    this.surfaces.open<GuideDialog, GuideData>(GuideDialog, {
      kind: 'dialog',
      title: DIALOG_TITLES[kind],
      origin: event.currentTarget as HTMLElement,
      data: { kind, choices: this.backups().choices, nowMs: this.nowMs() },
    });
  }
}
