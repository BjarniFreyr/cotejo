import { LANG } from './lang';
import { download } from './ui';

/** A year of 0, which is not known, should come as null: an empty cell. */
export type Cell = string | number | null | undefined;
export type Row = Cell[];

/** Between names in one cell: `;` and the comma are in many titles, and are what divides the columns. */
export const listed = (names: string[]) => names.join(' | ');

// Excel in Portuguese, and `read.csv2` in R, take the comma for the decimals and `;` between the columns. In English it is `read.csv`, with the usual ones.
const [BETWEEN, DECIMAL] = LANG === 'pt' ? [';', ','] : [',', '.'];

const written = (value: Cell) => {
  const text = typeof value === 'number' ? String(value).replace('.', DECIMAL) : value ?? '';
  return text.includes(BETWEEN) || /["\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
};

/** The first row has the names of the columns. The mark at the beginning is how Excel knows that it is UTF-8. */
export const toCsv = (rows: Row[]) => `\ufeff${rows.map((r) => `${r.map(written).join(BETWEEN)}\r\n`).join('')}`;

export const saveCsv = (name: string, rows: Row[]) => download(`${name}.csv`, toCsv(rows), 'text/csv');
