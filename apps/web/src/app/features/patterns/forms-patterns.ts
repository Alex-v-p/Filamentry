import { Component, ViewEncapsulation, signal } from '@angular/core';

import { Clock } from '../../core/format/clock';
import { FormsPatternsConflicts } from './forms-patterns-conflicts';
import { FormsPatternsControls } from './forms-patterns-controls';
import { FormsPatternsForms } from './forms-patterns-forms';
import { FormsPatternsLive } from './forms-patterns-live';
import { FormsPatternsPickers } from './forms-patterns-pickers';

/** The moment of the boards: Thu 15 Jan 2026, 18:16. */
const BOARD_NOW = Date.parse('2026-01-15T17:16:00Z');

/** Every state of the shared forms pieces, to compare with the design boards. Development only. */
@Component({
  selector: 'app-forms-patterns',
  imports: [
    FormsPatternsConflicts,
    FormsPatternsControls,
    FormsPatternsForms,
    FormsPatternsLive,
    FormsPatternsPickers,
  ],
  providers: [{ provide: Clock, useValue: { now: signal(BOARD_NOW) } }],
  encapsulation: ViewEncapsulation.None,
  styleUrl: './forms-patterns.css',
  template: `
    <main class="page flex flex-col gap-12">
      <app-forms-patterns-controls />
      <app-forms-patterns-pickers />
      <app-forms-patterns-forms />
      <app-forms-patterns-conflicts />
      <app-forms-patterns-live />
    </main>
  `,
})
export class FormsPatterns {}
