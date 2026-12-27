import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';

import { forgetKeptSaves } from '../../../core/saves/save-testing';
import { ActivityUndo } from './activity-undo';

/** What A1 needs and `ActivityUndo` doesn't have yet. */
interface TellsLastWindow {
  whenEnded(eventId: string, listener: () => void): void;
}

describe('an undo that is waited for', () => {
  afterEach(() => forgetKeptSaves());

  it.fails('A1: tells only the window that was opened last', async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });

    const undos = TestBed.inject(ActivityUndo) as ActivityUndo & TellsLastWindow;
    const first = vi.fn();
    const second = vi.fn();
    const save = undos.start('entry-1');

    undos.whenEnded('entry-1', first);
    undos.whenEnded('entry-1', second);
    void save.send();
    TestBed.inject(HttpTestingController)
      .expectOne((sent) => sent.method === 'POST')
      .flush({ event_id: 'undid', changes: {}, facts: {} });

    await vi.waitFor(() => expect(second).toHaveBeenCalledOnce());
    expect(first).not.toHaveBeenCalled();
  });
});
