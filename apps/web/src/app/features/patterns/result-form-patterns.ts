import { Component, Injectable, OnInit, inject, input } from '@angular/core';
import { NEVER, Observable, of, throwError } from 'rxjs';

import { ApiClient } from '../../core/api/api-client';
import { ApiProblem } from '../../core/api/problem';
import { PrintResultForm } from '../../shared/prints/result-form/result-form';
import { PatternScene, SCENES, SPOOL_ROWS } from './result-form-patterns.data';

/** Answers one cell from its fixed facts, so the form is checked without a printer. */
@Injectable()
class SceneApi {
  scene!: PatternScene;

  get(url: string): Observable<unknown> {
    if (url.endsWith('/form')) {
      return of(this.scene.facts);
    }

    if (url === '/api/v1/filament') {
      return of({ items: SPOOL_ROWS });
    }

    return of(this.scene.attempt);
  }

  post(url: string): Observable<unknown> {
    if (url.endsWith('/preview')) {
      return of(this.scene.effect ?? NO_EFFECT);
    }

    if (url.endsWith('/uploads/print-photos')) {
      return of({ id: 'photo' });
    }

    return this.scene.save === 'refused' ? throwError(() => DISK_FULL) : NEVER;
  }

  put(): Observable<unknown> {
    return of(this.scene.attempt);
  }

  delete(): Observable<unknown> {
    return of(undefined);
  }
}

const NO_EFFECT = { spools: [], is_saved_as: 'done', held_unknown_spool: false };

const DISK_FULL = new ApiProblem({
  kind: 'problem',
  status: 507,
  code: 'disk_full',
  detail: 'The server’s disk is full. Free some space first.',
});

@Component({
  selector: 'app-result-form-scene',
  imports: [PrintResultForm],
  providers: [SceneApi, { provide: ApiClient, useExisting: SceneApi }],
  template: `
    <section class="col g8">
      <h2 class="t3">{{ scene().title }}</h2>

      @if (scene().hint) {
        <p class="s m">{{ scene().hint }}</p>
      }

      <app-print-result-form host="panel" [input]="scene().input" />
    </section>
  `,
})
export class ResultFormScene implements OnInit {
  readonly scene = input.required<PatternScene>();

  private readonly api = inject(SceneApi);

  ngOnInit(): void {
    this.api.scene = this.scene();
  }
}

/** Every case of the result form. Development only. */
@Component({
  selector: 'app-result-form-patterns',
  imports: [ResultFormScene],
  template: `
    <h1 class="t1 mb-6">Result form</h1>

    <div class="grid grid-cols-[repeat(auto-fill,minmax(min(100%,420px),1fr))] items-start gap-6">
      @for (scene of scenes; track scene.title) {
        <app-result-form-scene [scene]="scene" />
      }
    </div>
  `,
  host: { class: 'block p-4' },
})
export class ResultFormPatterns {
  protected readonly scenes = SCENES;
}
