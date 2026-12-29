import { Component, booleanAttribute, input } from '@angular/core';

import { Icon } from '../../icon/icon';

/** The text of a mistake: icon plus words. */
@Component({
  selector: 'app-error-text',
  imports: [Icon],
  host: { class: 'err-t' },
  template: `
    <app-icon class="mt-0.5" name="warn" [size]="16" />
    <span><ng-content /></span>
  `,
})
export class ErrorText {}

/** Label above, hint, reason or mistake below (P7.1). */
@Component({
  selector: 'app-field-frame',
  imports: [ErrorText],
  host: { class: 'block min-w-0' },
  template: `
    <div
      class="field"
      [attr.role]="group() ? 'group' : null"
      [attr.aria-labelledby]="groupLabelId()"
    >
      @if (group()) {
        <span class="lab" [class.sr]="hideLabel()" [id]="fieldId() + '-label'">
          {{ label() }}

          @if (optional()) {
            <span class="m font-normal">(optional)</span>
          }
        </span>
      } @else {
        <label [class.sr]="hideLabel()" [id]="fieldId() + '-label'" [attr.for]="fieldId()">
          {{ label() }}

          @if (optional()) {
            <span class="m font-normal">(optional)</span>
          }
        </label>
      }

      <ng-content />

      @if (error()) {
        <div [id]="fieldId() + '-text'">
          <app-error-text>{{ error() }}</app-error-text>

          @if (text()) {
            <span class="s m">{{ text() }}</span>
          }
        </div>
      } @else if (text()) {
        <span class="s m" [id]="fieldId() + '-text'">{{ text() }}</span>
      }
    </div>
  `,
})
export class FieldFrame {
  readonly fieldId = input.required<string>();

  readonly label = input.required<string>();

  readonly hideLabel = input(false);

  readonly optional = input(false);

  /** Several controls under one label, such as hours and minutes. */
  readonly group = input(false, { transform: booleanAttribute });

  readonly error = input<string | null>(null);

  readonly text = input('');

  protected groupLabelId(): string | null {
    return this.group() ? `${this.fieldId()}-label` : null;
  }
}
