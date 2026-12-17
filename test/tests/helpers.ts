import { Page, expect } from '@playwright/test';

export const DEFAULT_TICKERS = ['AAPL', 'GOOGL', 'MSFT', 'AMZN', 'TSLA', 'NVDA', 'META', 'JPM', 'V', 'NFLX'];

export const t = (page: Page, id: string) => page.getByTestId(id);

export function parseMoney(s: string | null): number {
  const n = Number((s ?? '').replace(/[^0-9.\-]/g, ''));
  if (Number.isNaN(n)) throw new Error(`cannot parse money: ${s}`);
  return n;
}

export async function cash(page: Page): Promise<number> {
  return parseMoney(await t(page, 'header-cash').innerText());
}

export async function gotoApp(page: Page) {
  await page.goto('/');
  await expect(t(page, 'watchlist-row-AAPL')).toBeVisible();
}

export async function trade(page: Page, ticker: string, qty: number, side: 'buy' | 'sell') {
  await t(page, 'trade-ticker').fill(ticker);
  await t(page, 'trade-qty').fill(String(qty));
  await t(page, `trade-${side}`).click();
}
