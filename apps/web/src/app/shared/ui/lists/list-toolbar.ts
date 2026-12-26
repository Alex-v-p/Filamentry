import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  forwardRef,
  inject,
  input,
  linkedSignal,
  output,
  viewChild,
  effect,
  untracked,
} from '@angular/core';

import { ActionsHold } from '../button/actions-hold';
import { Selection } from './selection';
import { SelectionBar } from './selection-bar';

/**
 * The row above a list: the filters (attribute `listFilters`) and "Select". While selecting, the
 * bar with its actions (attribute `bulkActions`) takes that place.
 */
@Component({
  selector: 'app-list-toolbar',
  imports: [SelectionBar],
  // The actions are declared inside this element, so they ask here rather than the bar.
  providers: [{ provide: ActionsHold, useExisting: forwardRef(() => ListToolbar) }],
  host: { class: 'block min-h-13' },
  template: `
    @if (selection().selecting()) {
      <app-selection-bar
        [selection]="selection()"
        [label]="label()"
        [form]="form()"
        [docked]="docked()"
        (actions)="actions.emit($event)"
      >
        <ng-content select="[bulkActions]" />
      </app-selection-bar>
    }

    <div class="row g8 wrap min-h-13" [class.hidden]="selection().selecting()">
      <ng-content select="[listFilters]" />

      <span class="grow"></span>

      <button #select type="button" class="btn sm" (click)="startSelecting()">Select</button>
    </div>
  `,
})
export class ListToolbar implements ActionsHold {
  readonly selection = input.required<Selection>();

  /** `"Selected models"` */
  readonly label = input.required<string>();

  readonly form = input<'auto' | 'desktop' | 'phone'>('auto');

  readonly docked = input(true);

  readonly actions = output<HTMLElement>();

  private readonly selectButton = viewChild.required<ElementRef<HTMLButtonElement>>('select');

  private readonly bar = viewChild(SelectionBar);

  readonly waitReasonId = computed(() => this.bar()?.waitReasonId() ?? null);

  private readonly injector = inject(Injector);

  private readonly wasSelecting = linkedSignal<boolean, boolean>({
    source: () => this.selection().selecting(),
    computation: (_, previous) => previous?.source ?? false,
  });

  constructor() {
    effect(() => {
      const isSelecting = this.selection().selecting();
      const wasSelecting = this.wasSelecting();

      // Focus goes back to what opened the mode, once its button is visible again.
      if (wasSelecting && !isSelecting) {
        untracked(() =>
          afterNextRender(() => this.selectButton().nativeElement.focus(), {
            injector: this.injector,
          }),
        );
      }
    });
  }

  protected startSelecting(): void {
    this.selection().start();

    // "Select" is hidden now, so the focus moves to what took its place.
    afterNextRender(() => this.bar()?.focus(), { injector: this.injector });
  }
}
