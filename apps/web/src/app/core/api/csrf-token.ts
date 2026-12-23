import { Injectable } from '@angular/core';

/** Held apart from the session store, so that the interceptor does not depend on HTTP users. */
@Injectable({ providedIn: 'root' })
export class CsrfToken {
  value: string | null = null;
}
