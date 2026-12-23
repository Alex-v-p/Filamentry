import { Injectable } from '@angular/core';

@Injectable({ providedIn: 'root' })
export class Clipboard {
  /** False when the browser refused, for example without https. */
  async write(text: string): Promise<boolean> {
    try {
      await navigator.clipboard.writeText(text);

      return true;
    } catch {
      return false;
    }
  }
}
