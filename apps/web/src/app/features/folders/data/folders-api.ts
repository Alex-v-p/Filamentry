import { Injectable, inject } from '@angular/core';
import { Observable, firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { Toasts } from '../../../shared/ui/toast';
import type { FolderQuestion } from './folder-types';
import type { QuestionWords } from './folder-words';

/** One change with a key of its own; a failure is said in a toast and answers false. */
@Injectable({ providedIn: 'root' })
export class FolderChanges {
  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  async run(failed: string, call: (key: string) => Observable<unknown>): Promise<boolean> {
    try {
      await firstValueFrom(call(new RequestKey().keyFor(failed)));
    } catch (error) {
      this.toasts.error(`${failed} ${ApiProblem.from(error).detail}`);
      return false;
    }

    return true;
  }

  check(folderId: string): Promise<boolean> {
    return this.run('The folder isn’t checked.', (key) =>
      this.api.post('/api/v1/imports/folders/{folder_id}/check', {
        path: { folder_id: folderId },
        idempotencyKey: key,
      }),
    );
  }

  answer(
    folderId: string,
    question: FolderQuestion,
    answer: NonNullable<QuestionWords['yes']>['answer'],
  ): Promise<boolean> {
    return this.run('Your answer isn’t saved.', (key) =>
      this.api.post('/api/v1/imports/folders/{folder_id}/answer', {
        path: { folder_id: folderId },
        body: { question_id: question.id, answer },
        idempotencyKey: key,
      }),
    );
  }
}
