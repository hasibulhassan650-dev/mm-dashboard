/** A refresh step in a reader's words. The code name (engines/step_ledger.REPORTING_STEPS) stays in the data and the log; a step
 *  with no name here is shown as it is, never hidden, and tests/test_status_panel_words.py fails until it has one. */
const FEED_LABEL: Record<string, string> = {
  treasury: "Treasury auctions",
  omo: "OMO operations",
  callmoney: "Call money",
  fx: "FX auctions",
  refrate: "Reference rates",
  remittance: "Remittance",
  reserves: "FX reserves",
  policy: "Policy rates",
  monetary: "Monetary indicators",
  interbank_fx: "Interbank FX",
  fxrates: "Exchange rates",
  interbank_repo: "Interbank repo",
  bgiib: "Islamic bond (BGIIB)",
  sukuk: "Sukuk",
  holidays: "BB's holiday list",
  circulars: "Closure circulars",
  pipeline: "Cash-flow schedule",
  ladder: "Auction results in the ladder",
  self_heal: "Self-repair",
  known_absences: "Known gaps",
  backup: "Local backup",
  doctor: "Daily self-check",
  "secondary-gap-fill": "Secondary market backfill",
};

export function feedLabel(step: string): string {
  return FEED_LABEL[step] ?? step;
}
