import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Observable, Subject, of } from 'rxjs';

import { createEditForm } from '../../shared/ui/forms/form/edit-form';
import { createImmediateSave } from '../../shared/ui/forms/form/immediate-save';
import { confirmDelete } from '../../shared/ui/surface/confirm-delete';
import { enterTicks } from '../../shared/ui/surface/menu-ticks';
import { cleanUpPage, find, setUpSurfaces } from '../../shared/ui/surface/surface-testing';
import { Surfaces } from '../../shared/ui/surface/surfaces';
import { PendingSaves } from './pending-saves';
import { SaveActions } from './save-actions';
import { SaveOutcomes } from './save-outcomes';
import { FakeLookUps, NO_CONNECTION, apiProblem } from './save-testing';

/** Whether closing or reloading the tab shows the question of the browser. */
function asksBeforeLeaving(): boolean {
  return !window.dispatchEvent(new Event('beforeunload', { cancelable: true }));
}

async function pass(ms = 0): Promise<void> {
  TestBed.tick();
  await vi.advanceTimersByTimeAsync(ms);
  TestBed.tick();
}

type Send = () => Observable<unknown>;

const promiseOf = (send: Send) =>
  new Promise<void>((resolve, reject) =>
    send().subscribe({ next: () => resolve(), error: reject }),
  );

const immediately = (id: string) => (send: Send) =>
  TestBed.runInInjectionContext(() =>
    createImmediateSave<boolean>({ id, name: id, current: signal(false), send }),
  ).set(true);

const action = (doing: string) => (send: Send) =>
  void TestBed.inject(SaveActions).run({
    doing,
    notDone: 'Not done.',
    send,
    done: () => undefined,
  });

/** Everything that changes something without a form. */
const KINDS: { kind: string; waitsMs: number; start: (send: Send) => void }[] = [
  { kind: 'a switch', waitsMs: 300, start: immediately('suggest-tags') },
  { kind: 'a star', waitsMs: 300, start: immediately('star-model-12') },
  {
    kind: 'a tick in a menu',
    waitsMs: 300,
    start: (send) => {
      const tick = { id: 'workshop', text: 'Workshop', checked: false };
      const step = {
        title: 'Add to a collection',
        ticks: signal([tick]),
        save: () => promiseOf(send),
        failed: () => 'Workshop isn’t changed.',
      };

      enterTicks(step, TestBed.inject(PendingSaves), () => undefined).change(tick, true);
    },
  },
  { kind: 'an Undo', waitsMs: 0, start: action('undoing this') },
  { kind: 'an action on several items', waitsMs: 0, start: action('archiving 3 models') },
  {
    kind: 'a delete',
    waitsMs: 0,
    start: (send) => {
      confirmDelete(TestBed.inject(Surfaces), {
        title: 'Delete 1 file?',
        names: ['a.stl'],
        consequence: 'This can’t be undone.',
        keep: 'Keep file',
        delete: 'Delete 1 file',
        run: () => promiseOf(send),
      });
      TestBed.tick();
      (find('[data-surface-main] button') as HTMLElement).click();
    },
  },
];

describe.each([{ isBlocked: false }, { isBlocked: true }])(
  'the question before leaving the tab (local storage blocked: $isBlocked)',
  ({ isBlocked }) => {
    let lookUps: FakeLookUps;

    beforeEach(async () => {
      sessionStorage.clear();

      if (isBlocked) {
        const refuse = () => {
          throw new DOMException('Blocked', 'SecurityError');
        };

        vi.spyOn(window, 'localStorage', 'get').mockImplementation(refuse);
      }

      lookUps = new FakeLookUps();
      await setUpSurfaces({ providers: [{ provide: SaveOutcomes, useValue: lookUps }] });
      vi.useFakeTimers();
    });

    afterEach(async () => {
      vi.useRealTimers();
      await cleanUpPage();
      vi.restoreAllMocks();
      sessionStorage.clear();
    });

    describe.each(KINDS)('for $kind', ({ start, waitsMs }) => {
      function begin() {
        const answer = new Subject<unknown>();

        expect(asksBeforeLeaving()).toBe(false);
        start(() => answer);

        return answer;
      }

      it('comes from the first moment until it worked', async () => {
        const answer = begin();

        expect(asksBeforeLeaving()).toBe(true);
        await pass(waitsMs);
        expect(asksBeforeLeaving()).toBe(true);

        answer.next(null);
        await pass();
        expect(asksBeforeLeaving()).toBe(false);
      });

      it('comes as long as there is no answer', async () => {
        const answer = begin();

        await pass(waitsMs);
        answer.error(NO_CONNECTION);
        await pass();
        expect(asksBeforeLeaving()).toBe(true);

        lookUps.answer = { state: 'done' };
        await TestBed.inject(PendingSaves).lookUpNow();
        await pass();
        expect(asksBeforeLeaving()).toBe(false);
      });

      it('does not come once it certainly was not done', async () => {
        const answer = begin();

        await pass(waitsMs);
        answer.error(apiProblem('disk_full', 507));
        await pass();
        expect(asksBeforeLeaving()).toBe(false);
      });
    });

    it('does not come for a switch that ends where it began', async () => {
      const save = TestBed.runInInjectionContext(() =>
        createImmediateSave<boolean>({
          id: 'x',
          name: 'x',
          current: () => false,
          send: () => of(0),
        }),
      );

      save.set(true);
      save.set(false);
      await pass(300);
      expect(asksBeforeLeaving()).toBe(false);
    });

    it('comes for a form that isn’t saved, and for its toast after it closed', async () => {
      const answer = new Subject<unknown>();
      const form = TestBed.runInInjectionContext(() =>
        createEditForm<{ name: string }>({
          id: 'add-spool',
          record: { values: { name: '' }, version: null },
          fields: { name: { label: 'Name', noun: 'the name' } },
          send: () => answer,
          readStored: () => of(null),
          whenClosed: {
            name: ({ name }) => name,
            about: 'New spool',
            reopen: () => undefined,
            saved: () => undefined,
          },
        }),
      );

      expect(asksBeforeLeaving()).toBe(false);
      form.fields.name().value.set('Black E');
      void form.save();
      await pass();
      expect(asksBeforeLeaving()).toBe(true);

      answer.error(apiProblem('disk_full', 507));
      await pass();
      expect(form.problem()).not.toBeNull();
      expect(asksBeforeLeaving()).toBe(true);

      form.discard();
      await pass();
      expect(asksBeforeLeaving()).toBe(false);

      const pending = TestBed.inject(PendingSaves);

      pending.keep({
        id: 'closed',
        name: 'Black F',
        title: 'Black F',
        about: 'New spool',
        reopen: () => undefined,
        contents: null,
        save: null,
        problem: apiProblem('disk_full', 507),
        saved: () => undefined,
        released: () => undefined,
      });
      expect(asksBeforeLeaving()).toBe(true);
      pending.discardUnsaved(pending.unsaved());
      expect(asksBeforeLeaving()).toBe(false);
    });
  },
);
