/** The buttons that stand with each question. */
import { roundedGrams } from '../text/amount-text';
import type { PanelButton, WeighState } from './weigh-view-types';

export function buttonsOf(state: WeighState): PanelButton[] {
  const { preview, running, measured, printId, words } = state;
  const isForPrint = printId !== null;
  const save: PanelButton = {
    action: 'save',
    label: words?.save ?? (isForPrint ? 'Use this weight' : 'Save weight'),
    primary: true,
  };
  const cancel: PanelButton = { action: 'cancel', label: words?.cancel ?? 'Cancel' };
  const withCancel = (main: PanelButton): PanelButton[] => [main, cancel];
  const always = isForPrint || words !== null;

  switch (preview?.question) {
    case 'below_empty':
      return [
        save,
        { action: 'change_tare', label: 'Change the empty weight' },
        { action: 'pick_spool', label: 'Pick another spool' },
        ...(always ? [cancel] : []),
      ];
    case 'heavier': {
      const left = roundedGrams(preview.after?.net_g ?? '0', 'onSpool');

      return [
        { action: 'weigh_again', label: 'Weigh again', primary: true },
        { action: 'pick_spool', label: 'Pick another spool' },
        { action: 'save_right', label: `It’s right, save ${left}` },
        ...(always ? [cancel] : []),
      ];
    }
  }

  if (running && state.when === null) {
    const waits: PanelButton = { ...save, unavailable: 'Choose one first' };

    return always ? withCancel(waits) : [waits];
  }

  if (measured) {
    const withUse = { ...save, label: words?.save ?? 'Save weight and use' };

    return [withUse, always ? cancel : { ...cancel, computerOnly: true }];
  }

  if (always || preview?.question === 'short' || preview?.question === 'unconfirmed_prints') {
    return withCancel(save);
  }

  return [save, { action: 'next', label: 'Save and weigh next', phoneLabel: 'Save, next' }];
}
