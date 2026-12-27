/** The open questions of one folder: another disk, empty, gone or out of reach. */
import { Component, computed, inject, input, output } from '@angular/core';

import { Note } from '../../../shared/ui/feedback';
import type { Folder, FolderQuestion } from './folder-types';
import { QuestionWords, questionWords } from './folder-words';
import { FolderChanges } from './folders-api';

const SHOWN = 3;

@Component({
  selector: 'app-folder-questions',
  imports: [Note],
  host: { class: 'col g8' },
  template: `
    @for (entry of shown(); track entry.question.id) {
      <app-note kind="warn" [heading]="entry.words.heading" [body]="entry.words.body">
        <div noteAction class="row wrap g8">
          <button type="button" class="btn sm" (click)="tryAgain()">Try again</button>

          @if (entry.words.yes; as yes) {
            <button type="button" class="btn sm" (click)="say(entry.question, yes.answer)">
              {{ yes.label }}
            </button>
          }
        </div>
      </app-note>
    }

    @if (folder().questions.length > shownCount) {
      <p class="s m">and {{ folder().questions.length - shownCount }} more</p>
    }
  `,
})
export class FolderQuestions {
  readonly folder = input.required<Folder>();

  readonly changed = output<void>();

  private readonly changes = inject(FolderChanges);

  protected readonly shownCount = SHOWN;

  protected readonly shown = computed(() =>
    this.folder()
      .questions.slice(0, SHOWN)
      .map((question) => ({ question, words: questionWords(this.folder(), question) })),
  );

  protected async tryAgain(): Promise<void> {
    await this.changes.check(this.folder().id, () => this.changed.emit());
  }

  protected async say(
    question: FolderQuestion,
    answer: NonNullable<QuestionWords['yes']>['answer'],
  ): Promise<void> {
    await this.changes.answer(this.folder().id, question, answer, () => this.changed.emit());
  }
}
