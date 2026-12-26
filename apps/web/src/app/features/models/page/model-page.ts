/** The page of one model: its sections in their fixed order. */
import { Component, inject } from '@angular/core';

import { ModelStore } from '../data/model-store';
import { ModelFiles } from '../files/model-files';
import { ModelParts } from '../parts/model-parts';
import { PlatesBlock } from '../plates/plates-block';

@Component({
  selector: 'app-model-page',
  imports: [ModelFiles, ModelParts, PlatesBlock],
  templateUrl: './model-page.html',
})
export class ModelPage {
  protected readonly store = inject(ModelStore);
}
