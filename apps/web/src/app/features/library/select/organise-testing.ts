/** Opens a surface of the organise slice against a pretend server, for its specs. */
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Provider } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { find, openPanes, settle, setUpSurfaces } from '../../../shared/ui/surface/surface-testing';
import { DEVICE_STORAGE } from '../data/device-storage';
import { memoryStorage } from '../data/library-testing';

export async function setUpOrganise(providers: Provider[] = []): Promise<HttpTestingController> {
  await setUpSurfaces({
    providers: [
      provideHttpClient() as unknown as Provider,
      provideHttpClientTesting(),
      { provide: DEVICE_STORAGE, useValue: memoryStorage(null).storage },
      ...providers,
    ],
  });

  return TestBed.inject(HttpTestingController);
}

/** Answers every request to this address that is waiting. */
export async function answer(
  http: HttpTestingController,
  path: string,
  body: unknown,
  status = 200,
): Promise<void> {
  await settle();

  const requests = http.match((request) => request.url === path);

  if (requests.length === 0) {
    throw new Error(`Nothing asked for ${path}`);
  }

  for (const request of requests) {
    request.flush(body as object, { status, statusText: status === 200 ? 'OK' : 'Refused' });
  }

  await settle();
}

/** What the server says when the version that was sent isn't the newest any more. */
export const CHANGED_ELSEWHERE = {
  code: 'changed_elsewhere',
  detail: 'It was changed on another device.',
  status: 409,
  about_key: true,
};

/** The request gets no answer at all; what is waiting at this address is lost on the way. */
export async function loseAnswer(http: HttpTestingController, path: string): Promise<void> {
  await settle();
  http.expectOne((request) => request.url === path).error(new ProgressEvent('error'));
  await settle();
}

export function button(text: string): HTMLElement {
  const found = [...document.querySelectorAll<HTMLElement>('button, a')].find(
    (element) => element.textContent?.trim() === text,
  );

  if (!found) {
    throw new Error(`No button “${text}”`);
  }

  return found;
}

export async function press(text: string): Promise<void> {
  button(text).click();
  await settle();
}

export async function type(selector: string, text: string): Promise<void> {
  const field = find(selector) as HTMLInputElement;

  field.value = text;
  field.dispatchEvent(new Event('input'));
  await settle();
}

export const dialogText = (): string =>
  openPanes()
    .map((pane) => pane.textContent)
    .join(' ');

export const toastText = (): string =>
  document.querySelector('[data-above-surfaces]')?.textContent ?? '';

export function bulkAnswer(
  items: { id: string; refusal?: string }[],
  changed = items.filter((item) => !item.refusal).length,
) {
  return {
    changed,
    event_id: changed > 0 ? 'event-1' : null,
    items: items.map(({ id, refusal }) => ({
      id,
      name: id,
      state: refusal ? 'refused' : 'done',
      problem: refusal ? { code: refusal, detail: 'Filamentry couldn’t save this one' } : null,
    })),
  };
}
