import { Component } from '@angular/core';

/** The hatched bar beside an unknown amount. The word "Unknown" carries the meaning. */
@Component({
  selector: 'app-hatch',
  host: {
    class: 'hatch inline-block h-4 w-14 rounded-s border border-line-strong',
    'aria-hidden': 'true',
  },
  template: '',
})
export class Hatch {}
