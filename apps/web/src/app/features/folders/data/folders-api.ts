import { Injectable, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { ActionOutcome, SaveActions } from '../../../core/saves/save-actions';
import type { FolderQuestion } from './folder-types';
import type { QuestionWords } from './folder-words';

/** The changes to a folder that more than one page makes. */
@Injectable({ providedIn: 'root' })
export class FolderChanges {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  /** `changed` reads the folder again, once it is known how it ended. */
  check(folderId: string, changed: () => void): Promise<ActionOutcome> {
    return this.actions.run({
      doing: 'checking the folder',
      notDone: 'The folder isn’t checked.',
      send: (key) =>
        this.api.post('/api/v1/imports/folders/{folder_id}/check', {
          path: { folder_id: folderId },
          idempotencyKey: key,
        }),
      done: () => changed(),
      refused: changed,
    });
  }

  answer(
    folderId: string,
    question: FolderQuestion,
    answer: NonNullable<QuestionWords['yes']>['answer'],
    changed: () => void,
  ): Promise<ActionOutcome> {
    return this.actions.run({
      doing: 'saving your answer',
      notDone: 'Your answer isn’t saved.',
      send: (key) =>
        this.api.post('/api/v1/imports/folders/{folder_id}/answer', {
          path: { folder_id: folderId },
          body: { question_id: question.id, answer },
          idempotencyKey: key,
        }),
      done: () => changed(),
      refused: changed,
    });
  }
}
