import { Component, ElementRef, input, model, viewChildren } from '@angular/core';

export interface SectionTab {
  id: string;
  text: string;
}

const STEPS: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1 };

/** Sections of one page (P1). Give the panel below it `role="tabpanel"` and the tab's text. */
@Component({
  selector: 'app-section-tabs',
  host: { class: 'block' },
  template: `
    <div
      class="flex items-center gap-1 border-b border-line"
      role="tablist"
      [attr.aria-label]="label()"
    >
      @for (tab of tabs(); track tab.id; let index = $index) {
        <button
          #tabButton
          type="button"
          role="tab"
          class="h-11 border-b-2 px-3.5"
          [class]="
            tab.id === selected()
              ? 'border-ink font-semibold text-ink'
              : 'border-transparent font-medium text-ink-2 hover:bg-hover'
          "
          [attr.aria-selected]="tab.id === selected()"
          [tabIndex]="tab.id === selected() ? 0 : -1"
          (click)="selected.set(tab.id)"
          (keydown)="move($event, index)"
        >
          {{ tab.text }}
        </button>
      }
    </div>
  `,
})
export class SectionTabs {
  readonly label = input('Sections');

  readonly tabs = input.required<readonly SectionTab[]>();

  readonly selected = model.required<string>();

  private readonly buttons = viewChildren<ElementRef<HTMLButtonElement>>('tabButton');

  protected move(event: KeyboardEvent, index: number): void {
    const count = this.tabs().length;
    const targets: Record<string, number> = { Home: 0, End: count - 1 };
    const target = targets[event.key] ?? (index + STEPS[event.key] + count) % count;

    if (Number.isNaN(target)) {
      return;
    }

    event.preventDefault();
    this.selected.set(this.tabs()[target].id);
    this.buttons()[target].nativeElement.focus();
  }
}
