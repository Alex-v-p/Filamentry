/** "Can't tell for 7 more" and "Doesn't fit, 4": five rows, then all. */
import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  input,
  output,
  signal,
} from '@angular/core';

import type { OfflineFitRow } from '../data/offline-view';
import { FitRowView } from './fit-row';

const SHOWN_AT_FIRST = 5;

@Component({
  selector: 'app-fit-section',
  imports: [FitRowView],
  host: { class: 'block min-w-0' },
  template: `
    <section>
      <h2 class="t2">{{ heading() }}</h2>

      <p class="m">{{ line() }}</p>

      <ul>
        @for (row of shown(); track row.model.id) {
          <li class="border-line [&+li]:border-t">
            <app-fit-row
              [row]="row"
              [listedIds]="listedIds()"
              [isChecking]="isChecking()"
              (checkAgain)="checkAgain.emit()"
            />
          </li>
        }
      </ul>

      @if (shown().length < rows().length) {
        <button type="button" class="btn sm quiet mt-2" (click)="showAll()">
          Show all {{ rows().length }}
        </button>
      }
    </section>
  `,
})
export class FitSection {
  readonly heading = input.required<string>();

  /** Under the heading. */
  readonly line = input.required<string>();

  readonly rows = input.required<readonly OfflineFitRow[]>();

  readonly listedIds = input<readonly string[]>([]);

  readonly isChecking = input(false);

  readonly checkAgain = output<void>();

  protected readonly showsAll = signal(false);

  private readonly injector = inject(Injector);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected readonly shown = computed(() =>
    this.showsAll() ? this.rows() : this.rows().slice(0, SHOWN_AT_FIRST),
  );

  /** The button goes away, so the focus moves to the first row it brought. */
  protected showAll(): void {
    const firstNew = this.shown().length;

    this.showsAll.set(true);

    afterNextRender(
      () => this.element.querySelectorAll<HTMLElement>('[data-model-link]')[firstNew]?.focus(),
      { injector: this.injector },
    );
  }
}
