import { Component, computed, input, output } from '@angular/core';

/** "I sliced the plate as it is now". Never ticked beforehand. */
@Component({
  selector: 'app-sliced-as-now',
  host: { class: 'panel col g8 p-5' },
  template: `
    @if (isCleared()) {
      <p class="s" role="status">
        {{ name() || 'The plate' }} changed meanwhile. Check the choices again.
      </p>
    }

    <label class="check">
      <input
        type="checkbox"
        [checked]="isTicked()"
        (change)="toggle($any($event.target).checked)"
      />

      <span>I sliced the plate as it is now</span>
    </label>

    <span class="s m">Without this the figures stay “Not confirmed yet” and can’t be planned.</span>
  `,
})
export class SlicedAsNow {
  readonly plates = input.required<readonly string[]>();

  readonly ticks = input<readonly string[]>([]);

  /** `review.ticks_cleared`: the server no longer counts the tick that the draft holds. */
  readonly isCleared = input(false);

  /** Of the model, for the message. */
  readonly name = input('');

  readonly answered = output<string[]>();

  protected readonly isTicked = computed(
    () =>
      !this.isCleared() &&
      this.plates().length > 0 &&
      this.plates().every((key) => this.ticks().includes(key)),
  );

  protected toggle(isOn: boolean): void {
    const others = this.ticks().filter((key) => !this.plates().includes(key));

    this.answered.emit([...others, ...(isOn ? this.plates() : [])]);
  }
}
