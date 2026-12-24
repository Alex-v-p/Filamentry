import { HttpTestingController } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { cleanUpPage, find, openPanes, settle } from '../../../shared/ui/surface/surface-testing';
import { answer, press, setUpOrganise, toastText, type } from '../select/organise-testing';
import { FilamentNaming } from './filament-naming';

const PLATE = '/api/v1/imports/plates/plate-1';

const NAMES = `${PLATE}/filament-names`;

const plate = {
  total_grams: '12.50',
  channels: [{ channel: 2, material: 'PLA', colour_name: null, colour_hex: null, grams: '12.50' }],
};

describe('naming the filament of a plate', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    sessionStorage.clear();
    http = await setUpOrganise();
  });

  afterEach(cleanUpPage);

  async function chooseBlack(): Promise<void> {
    TestBed.inject(FilamentNaming).open('plate-1', 'colour', find('#opener'));
    await answer(http, PLATE, plate);
    find('[role=radio]:nth-child(2)').click();
    await settle();
    await press('Save');
  }

  it('sends the chosen name with its code, and no grams', async () => {
    await chooseBlack();

    expect(http.expectOne(NAMES).request.body).toEqual({
      channels: [{ channel: 2, colour_name: 'Black', colour_hex: '#2A2D2B' }],
    });
  });

  it('keeps the dialog open while nothing is chosen', async () => {
    TestBed.inject(FilamentNaming).open('plate-1', 'material', find('#opener'));
    await answer(http, PLATE, { ...plate, channels: [] });
    await press('Save');

    expect(openPanes()).toHaveLength(1);

    await type('input[type=text]', 'PETG');
    await press('Save');

    expect(http.expectOne(NAMES).request.body).toEqual({
      channels: [{ channel: 1, material: 'PETG' }],
    });
  });

  it('offers no second try when the file names the filament itself', async () => {
    await chooseBlack();
    await answer(
      http,
      NAMES,
      {
        code: 'named_by_file',
        detail: 'The file already names this filament.',
        status: 409,
        about_key: true,
      },
      409,
    );

    expect(toastText()).toContain('The file already names this filament.');
    expect(toastText()).not.toContain('Try again');
  });
});
