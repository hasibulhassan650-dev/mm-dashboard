// Shared nav config — the ONLY nav definition. Rendered by AppShell's sidebar.
//
// There used to be a second, unused components/Nav.tsx. It was dead code
// (imported nowhere) and it caused a real failure: a nav rework went into it,
// passed its own test, and changed nothing on screen, while /schedule and
// /auctions stayed missing from the sidebar — which is why they could not be
// found. tests/test_navigation.py now checks THIS file and fails if a second
// nav definition appears or if this one stops being imported.
export interface NavItem { href: string; label: string; icon: string; }

export const NAV: NavItem[] = [
  { href: "/",            label: "Overview",        icon: "grid" },
  { href: "/auctions",    label: "Auctions",        icon: "doc" },
  { href: "/schedule",    label: "Schedule",        icon: "flow" },
  { href: "/auction-data", label: "Auction Data",    icon: "doc" },
  { href: "/cashflows",   label: "Cash Flows",      icon: "flow" },
  { href: "/forecast",    label: "Forecast",        icon: "pulse" },
  { href: "/omo",         label: "OMO",             icon: "layers" },
  { href: "/repo",        label: "Repo",            icon: "layers" },
  { href: "/callmoney",   label: "Call Money",      icon: "pulse" },
  { href: "/yields",      label: "Yields",          icon: "curve" },
  { href: "/fxmarket",    label: "FX Market",       icon: "swap" },
  // Not "FX Auctions": this is BB's USD/BDT intervention, and while it was the
  // only entry containing the word "Auctions" it drew anyone looking for
  // treasury auctions to the wrong page.
  { href: "/fx",          label: "FX Intervention", icon: "swap" },
  { href: "/refrate",     label: "Ref Rates",       icon: "ruler" },
  { href: "/macro",       label: "External",        icon: "globe" },
  { href: "/monetary",    label: "Monetary",        icon: "bank" },
  { href: "/securities",  label: "Securities",      icon: "doc" },
  { href: "/portfolio",   label: "Portfolio",       icon: "briefcase" },
  { href: "/explore",     label: "Explore",         icon: "grid" },
  { href: "/research",    label: "Research",        icon: "pulse" },
  { href: "/islamic",     label: "Islamic Window",  icon: "bank" },
  { href: "/export",      label: "Export",          icon: "doc" },
  { href: "/desk",        label: "Desk Entry",      icon: "ruler" },
  { href: "/press",       label: "Press Releases",  icon: "doc" },
  { href: "/liquidity-watch", label: "Liquidity Watch", icon: "pulse" },
  { href: "/guardian",    label: "Guardian",        icon: "pulse" },
  { href: "/glossary",    label: "Glossary",        icon: "book" },
];

// Pages that are not in the menu: the heading they carry, and the menu entry they belong to.
const OFF_MENU: Record<string, NavItem> = {
  "/drilldown": { href: "/cashflows", label: "Day Detail", icon: "flow" },
  "/login": { href: "/login", label: "Sign in", icon: "doc" },
};

/** The heading and the highlighted menu entry for a path. An unknown one is not "Overview": that heading stood over the day
 *  drilldown and over every 404. */
export function navByPath(path: string): NavItem {
  return NAV.find((n) => n.href === path) || OFF_MENU[path] || { href: path, label: "Page not found", icon: "doc" };
}
