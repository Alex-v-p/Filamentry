/** The synthetic models of board P13. */

export interface PrintedModel {
  id: string;
  name: string;
  colour: string;
  seconds: number | null;
  time: string | null;
  printedAt: string;
  printed: string;
}

export const MODELS: PrintedModel[] = [
  {
    id: 'sleeve',
    name: 'Kabeldoorvoerbeschermingshuls voor netwerkkabels',
    colour: '#2A2D2B',
    seconds: 7800,
    time: '2 h 10 min',
    printedAt: '2026-01-10',
    printed: 'Sat 10 Jan',
  },
  {
    id: 'comb',
    name: 'Cable comb, 7 slots',
    colour: '#E0682A',
    seconds: 5040,
    time: '1 h 24 min',
    printedAt: '2026-01-09',
    printed: 'Fri 9 Jan',
  },
  {
    id: 'hook',
    name: 'Headphone hook',
    colour: '#93AD8C',
    seconds: null,
    time: null,
    printedAt: '2026-01-04',
    printed: 'Sun 4 Jan',
  },
  {
    id: 'hub',
    name: 'Spool hub adapter',
    colour: '#34699F',
    seconds: 11_100,
    time: '3 h 5 min',
    printedAt: '2025-12-28',
    printed: '28 Dec 2025',
  },
];
