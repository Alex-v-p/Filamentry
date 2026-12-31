import { Component, computed, input, output } from '@angular/core';

export interface FiguresChoice {
  use_new_figures: string[];
  keep_figures: string[];
}

/** The figures of the file, or the ones that are there (B32.2). Nothing is chosen beforehand. */
@Component({
  selector: 'app-choose-figures',
  host: { class: 'panel col g8 p-5' },
  template: `
    <h2 class="t2">Which figures should count?</h2>

    <fieldset class="col g8">
      <legend class="sr">Which figures should count?</legend>

      <label class="radio">
        <input
          type="radio"
          name="figures"
          [checked]="chosen() === 'new'"
          (change)="choose('new')"
        />

        <span>The new figures of this file</span>
      </label>

      <label class="radio">
        <input
          type="radio"
          name="figures"
          [checked]="chosen() === 'keep'"
          (change)="choose('keep')"
        />

        <span>Keep the figures that are there</span>
      </label>
    </fieldset>
  `,
})
export class ChooseFigures {
  /** The keys of the plates the question is about. */
  readonly plates = input.required<readonly string[]>();

  readonly useNew = input<readonly string[]>([]);

  readonly keep = input<readonly string[]>([]);

  readonly answered = output<FiguresChoice>();

  protected readonly chosen = computed(() => {
    const plates = this.plates();

    if (plates.length > 0 && plates.every((key) => this.useNew().includes(key))) {
      return 'new';
    }

    return plates.length > 0 && plates.every((key) => this.keep().includes(key)) ? 'keep' : null;
  });

  protected choose(choice: 'new' | 'keep'): void {
    const others = (keys: readonly string[]) => keys.filter((key) => !this.plates().includes(key));

    this.answered.emit({
      use_new_figures: [...others(this.useNew()), ...(choice === 'new' ? this.plates() : [])],
      keep_figures: [...others(this.keep()), ...(choice === 'keep' ? this.plates() : [])],
    });
  }
}
