import { datesIn } from "@/lib/format";

/** An integrity check (validate.py's add("name", …)) in a reader's words. The code name stays in the data and the exports; a check
 *  with no name here is shown as it is, never hidden, and tests/test_rendered_pages_dec2026.py fails until it has one. */
const CHECK_LABEL: Record<string, string> = {
  "auction-notice": "Auction notice",
  auctions: "Auction calendar",
  "bb-outage": "BB's website",
  bgiib: "BGIIB",
  buyback: "Bond buyback",
  calendar: "Holiday calendar",
  "calendar-list": "Holiday calendar",
  "calendar-notice": "Closure circular",
  callmoney: "Call money",
  coupons: "Coupons",
  "cross-source": "Two sources compared",
  desk: "Desk entries",
  doctor: "Automatic repair",
  drift: "Data drift",
  "events-roll": "Payment dates",
  flows: "Cash-flow ladder",
  freshness: "Late data",
  fx: "FX auctions",
  "fx-news": "FX auctions",
  fxmarket: "Interbank FX",
  fxrates: "Exchange rates",
  guardian: "Guardian",
  "ladder-recon": "Cash-flow ladder",
  maturities: "Maturities",
  monetary: "Monetary indicators",
  "news-nature": "Liquidity news",
  "news-source": "News feed",
  "news-watch": "News watch",
  omo: "OMO",
  "omo-coverage": "OMO",
  "omo-ledger": "OMO ledger",
  "omo-policy": "OMO rates",
  "pc-silent": "Desk PC",
  policy: "Policy rates",
  press: "Press releases",
  reads: "Reads of BB",
  refrate: "Reference rates",
  remittance: "Remittance",
  repo: "Interbank repo",
  reserves: "FX reserves",
  source: "BB page layout",
  sukuk: "Sukuk",
  yields: "Auction results",
};

export function checkLabel(table: string): string {
  return CHECK_LABEL[table] ?? table;
}

/** The message without the check's own name in front of it ("calendar: holiday_calendar reaches …" beside a Calendar label). */
const body = (message: string) => message.replace(/^[a-z][a-z-]*:\s*/, "");

/** A stored message split into text (dates in the site's style) and the links it cites, so a table never prints a 70-character address. */
export function checkParts(message: string): { text: string; href?: string }[] {
  return body(message).split(/(https?:\/\/[^\s)]+)/).filter(Boolean)
    .map((s) => (/^https?:\/\//.test(s) ? { text: "source", href: s } : { text: datesIn(s) }));
}

/** One readable line for a banner: the subject in words, the first sentence, no record id or address, cut at a word (audit A3-08). */
export function checkLine(message: string): string {
  let s = body(message).replace(/^pr\d+:\s*/, "").replace(/\(?https?:\/\/\S+\)?/g, "").replace(/\s+/g, " ").trim();
  s = s.split(/(?<=\.)\s/)[0];
  if (s.length > 220) s = s.slice(0, s.lastIndexOf(" ", 220)) + "…";
  s = s.replace(/^[a-z]+(_[a-z]+)+(?=:)/, (id) => id.replace(/_/g, " "));   // a feed's id: "dailystar_banking"
  return datesIn(`${checkLabel(message.split(":")[0].trim())}: ${s}`);
}

/** "cleared after 4d 4h (1 sighting(s))" → "… (1 sighting)". */
export const sightings = (s: string) =>
  s.replace(/(\d+) sighting\(s\)/, (_, n: string) => `${n} sighting${n === "1" ? "" : "s"}`);
