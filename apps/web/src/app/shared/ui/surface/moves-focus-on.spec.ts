import { Component, signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';

import { FilterChip } from '../lists';
import { MovesFocusOn } from './moves-focus-on';

@Component({
  imports: [FilterChip, MovesFocusOn],
  template: `
    <h1>Library</h1>

    @if (showsBlock()) {
      <section>
        <h2>Nothing matches</h2>

        @if (hasProblem()) {
          <button class="near" appMovesFocusOn (click)="press()">Try again</button>

          <button class="named" appMovesFocusOn=".chips" (click)="press()">Remove</button>
        }
      </section>
    }

    <div class="chips">
      @for (name of names(); track name) {
        <app-filter-chip
          data-row
          appMovesFocusOn
          [label]="name"
          [values]="[name]"
          (remove)="remove(name)"
        />
      }
    </div>
  `,
})
class TestPage {
  readonly showsBlock = signal(true);

  readonly hasProblem = signal(true);

  readonly names = signal(['PETG', 'Black', 'Proven']);

  /** What a press does; a refused change does nothing. */
  isRefused = false;

  press(): void {
    this.hasProblem.set(this.isRefused);
  }

  remove(name: string): void {
    this.names.update((names) => names.filter((other) => other !== name));
  }
}

describe('a button that its own click takes off the page', () => {
  let fixture: ComponentFixture<TestPage>;

  const find = (selector: string) =>
    (fixture.nativeElement as HTMLElement).querySelector<HTMLElement>(selector)!;

  /** The observer reports a removal a moment later. */
  async function settle(): Promise<void> {
    fixture.detectChanges();
    await new Promise((resolve) => setTimeout(resolve));
  }

  async function press(selector: string): Promise<void> {
    find(selector).focus();
    find(selector).click();
    await settle();
  }

  const focusedText = () => document.activeElement?.textContent?.trim();

  beforeEach(() => {
    fixture = TestBed.createComponent(TestPage);
    fixture.detectChanges();
  });

  it('hands the focus to the heading above it, and to the page’s when that goes too', async () => {
    await press('.near');
    expect(focusedText()).toBe('Nothing matches');

    fixture.componentInstance.showsBlock.set(false);
    await settle();
    expect(focusedText()).toBe('Library');
  });

  it('hands the focus to the control in what the selector names', async () => {
    await press('.named');

    expect(document.activeElement).toBe(find('app-filter-chip button'));
  });

  it('keeps the focus when the change is refused', async () => {
    fixture.componentInstance.isRefused = true;
    await press('.near');

    expect(document.activeElement).toBe(find('.near'));
  });

  it('moves from a chip to the next one, else to the one before, else to the heading', async () => {
    const cross = (name: string) => `[aria-label="Remove filter: ${name}"]`;

    await press(cross('Black'));
    expect(focusedText()).toBe('Proven');

    await press(cross('Proven'));
    expect(focusedText()).toBe('PETG');

    await press(cross('PETG'));
    expect(focusedText()).toBe('Nothing matches');
  });

  it('leaves the focus where the owner went meanwhile', async () => {
    find('.near').click();
    find('app-filter-chip button').focus();
    await settle();

    expect(document.activeElement).toBe(find('app-filter-chip button'));
  });
});
