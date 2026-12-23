import { Component, ElementRef, computed, effect, inject, input, output } from '@angular/core';

import { SwitchField } from '../../../shared/ui/forms';
import type { ViewShape } from './view-source';

interface PlateGroup {
  plate: string | null;
  shapes: ViewShape[];
}

/** The shapes in the view, to show or hide one by one, only for looking (board G8.11). */
@Component({
  selector: 'app-shapes-list',
  imports: [SwitchField],
  host: { class: 'panel block overflow-y-auto px-3 py-1', role: 'group', 'aria-label': 'Shapes' },
  template: `
    @for (group of groups(); track group.plate) {
      @if (groups().length > 1) {
        <p class="s m pt-2">
          {{ group.plate === null ? 'On no plate' : 'Plate ' + group.plate }}
        </p>
      }

      <ul>
        @for (shape of group.shapes; track shape.id; let index = $index) {
          <li
            class="flex min-h-11 flex-col justify-center"
            [class.border-t]="index > 0"
            [class.border-line]="index > 0"
            [class.bg-selected]="shape.isHighlighted"
            [attr.data-shape]="shape.id"
          >
            <app-switch-field
              quiet
              [label]="shape.name"
              [checked]="shape.isShown"
              (checkedChange)="toggled.emit({ id: shape.id, isShown: $event })"
            />
          </li>
        }
      </ul>
    }
  `,
})
export class ShapesList {
  readonly shapes = input.required<readonly ViewShape[]>();

  readonly toggled = output<{ id: string; isShown: boolean }>();

  protected readonly groups = computed(() => {
    const groups: PlateGroup[] = [];

    for (const shape of this.shapes()) {
      const group = groups.find(({ plate }) => plate === shape.plate);

      if (group) {
        group.shapes.push(shape);
      } else {
        groups.push({ plate: shape.plate, shapes: [shape] });
      }
    }

    return groups;
  });

  private readonly highlighted = computed(
    () => this.shapes().find((shape) => shape.isHighlighted)?.id ?? null,
  );

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  constructor() {
    // A shape chosen in the picture can be far down a long list.
    effect(() => {
      const id = this.highlighted();

      if (id !== null) {
        this.element.querySelector(`[data-shape="${id}"]`)?.scrollIntoView?.({ block: 'nearest' });
      }
    });
  }

  /** To the first shape. */
  focus(): void {
    this.element.querySelector<HTMLElement>('[role=switch]')?.focus();
  }
}
