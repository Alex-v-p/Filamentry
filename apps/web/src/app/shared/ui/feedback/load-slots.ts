/** The parts a caller gives to `app-load-state`, each as an `ng-template`. */
import { Directive, TemplateRef, inject } from '@angular/core';

export interface LoadContentContext<Data> {
  $implicit: Data;
}

@Directive({ selector: 'ng-template[appLoadContent]' })
export class LoadContent {
  readonly template = inject<TemplateRef<LoadContentContext<unknown>>>(TemplateRef);
}

@Directive({ selector: 'ng-template[appLoadSkeleton]' })
export class LoadSkeleton {
  readonly template = inject<TemplateRef<unknown>>(TemplateRef);
}

@Directive({ selector: 'ng-template[appLoadEmpty]' })
export class LoadEmpty {
  readonly template = inject<TemplateRef<unknown>>(TemplateRef);
}

@Directive({ selector: 'ng-template[appLoadNoResults]' })
export class LoadNoResults {
  readonly template = inject<TemplateRef<unknown>>(TemplateRef);
}
