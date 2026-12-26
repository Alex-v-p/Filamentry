import { Component } from '@angular/core';

import { MissingPage } from '../../../core/shell/missing-page';

/** Stands in until slice S5 builds this page. */
@Component({
  selector: 'app-confirm-page',
  imports: [MissingPage],
  template: '<app-missing-page [built]="false" />',
})
export class ConfirmPage {}
