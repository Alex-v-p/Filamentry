/** The material and colour chips, with "Other" opening in place (H4, H16.9, H18.1). */
import { Component, input } from '@angular/core';
import { FieldTree, FormField } from '@angular/forms/signals';

import { ColourField, FilamentColour, SegmentedField, TextField } from '../../../shared/ui/forms';
import { COLOURS, MATERIALS, OTHER } from './description';

@Component({
  selector: 'app-material-colour-fields',
  imports: [ColourField, FormField, SegmentedField, TextField],
  host: { class: 'col g16' },
  template: `
    <app-segmented-field label="Material" [choices]="materials" [formField]="material()" />

    @if (material()().value() === other) {
      <app-text-field label="Other material" [formField]="materialOther()" />
    }

    <app-segmented-field label="Colour" [choices]="colours" [formField]="colour()" />

    @if (colour()().value() === other) {
      <app-colour-field label="Other colour" [formField]="otherColour()" />
    }
  `,
})
export class MaterialColourFields {
  readonly material = input.required<FieldTree<string | null>>();

  readonly materialOther = input.required<FieldTree<string>>();

  readonly colour = input.required<FieldTree<string | null>>();

  readonly otherColour = input.required<FieldTree<FilamentColour | null>>();

  protected readonly other = OTHER;

  protected readonly materials = MATERIALS.map((value) => ({ value, text: value }));

  protected readonly colours = COLOURS.map((value) => ({ value, text: value }));
}
