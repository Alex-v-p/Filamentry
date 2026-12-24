/** Opens "Set colour" and "Set material", saves what was chosen and checks the lists again. */
import { Injectable, inject } from '@angular/core';
import { catchError, of, throwError } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { SaveActions } from '../../../core/saves/save-actions';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { LibraryChanges } from '../tags/library-changes';
import { FilamentNameData, FilamentNameDialog } from './filament-name-dialog';
import { FACT_WORDS, FilamentFact, FilamentName } from './filament-name-words';

@Injectable({ providedIn: 'root' })
export class FilamentNaming {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly changes = inject(LibraryChanges);

  open(plateId: string, fact: FilamentFact, origin: HTMLElement): void {
    this.surfaces.open<FilamentNameDialog, FilamentNameData>(FilamentNameDialog, {
      kind: 'dialog',
      title: FACT_WORDS[fact].title,
      origin,
      data: { plateId, fact, save: (names) => this.save(plateId, fact, names) },
    });
  }

  private save(plateId: string, fact: FilamentFact, channels: FilamentName[]): void {
    void this.saves.run<unknown>({
      doing: `saving the ${fact}`,
      notDone: `The ${fact} isn’t saved.`,
      send: (idempotencyKey) =>
        this.api
          .post('/api/v1/imports/plates/{plate_id}/filament-names', {
            path: { plate_id: plateId },
            body: { channels },
            idempotencyKey,
          })
          .pipe(catchError((error) => this.namedByFile(error))),
      done: (answer) => {
        // The file got a name meanwhile: the list is read again and shows it.
        this.changes.changed();

        if (answer instanceof ApiProblem) {
          this.toasts.error(answer.detail);
          return;
        }

        return { text: FACT_WORDS[fact].saved };
      },
    });
  }

  /** Trying again can't help: the file names this filament, and its names stay. */
  private namedByFile(error: unknown) {
    const problem = ApiProblem.from(error);

    return problem.code === 'named_by_file' ? of(problem) : throwError(() => error);
  }
}
