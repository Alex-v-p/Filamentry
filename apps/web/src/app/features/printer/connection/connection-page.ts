import { Component } from '@angular/core';

import { MissingPage } from '../../../core/shell/missing-page';

/** Stands in until slice S4 builds this page. */
@Component({
  selector: 'app-connection-page',
  imports: [MissingPage],
  template: '<app-missing-page [built]="false" />',
})
export class ConnectionPage {}
