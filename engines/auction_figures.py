"""Two figures on BB's auction-results page that some rows carry in the wrong unit or the wrong column - settled by BB's own row.

Sale value (the cash paid, crore) and weighted average price (per 100 face) are tied together: sale = face sold x price / 100.

* 13-Oct-2011 91D: BB printed the sale value in taka (2,940,267,776), 19-Jun-2008 28D ten times too large (4,215.69 cr against 784 cr of
  bids). Face and price prove the unit: at 98.0089 the 300 cr accepted cost 294.03 cr, the printed digits exactly 10^7 times that.
* 22-Apr-2025 10Y and 02-Dec-2025 2Y: the price column holds the weighted average YIELD (12.4218, inside that auction's accepted yield
  range of 12.39-12.48). Five 2019-2021 rows hold 0. Neither is a price.

A sale value LARGER than face x price is not an error by itself: it includes what was devolved on the dealers and BB. Only an exact power
of ten, beyond everything that was bid, is a unit slip. What cannot be proven is returned as unknown, never adjusted by feel.
"""
import math
from typing import Optional, Tuple

# BB's lowest real price on record is 72.96 (20Y, May-2024) and its highest 129.25 (15Y, Jun-2021).
PRICE_LOW, PRICE_HIGH = 40.0, 200.0


def settle(sale: Optional[float], price: Optional[float], accepted: Optional[float],
           bids: Optional[float]) -> Tuple[Optional[float], Optional[float], list]:
    """(sale value in crore, price per 100, [what was corrected or refused, in words]). Figures that agree come back unchanged."""
    notes = []
    if price is not None and not (PRICE_LOW <= price <= PRICE_HIGH):
        notes.append(f"weighted average price printed as {price:g}, which is not a price per 100 of face; left unknown")
        price = None
    if sale and accepted and sale > 0 and accepted > 0:
        ratio = sale / accepted * 100 / (price or 100)          # 1 = exactly the accepted face at BB's own price
        power = round(math.log10(ratio))
        if price and power and abs(ratio / 10 ** power - 1) < 0.005 and (power < 0 or not bids or sale > bids):
            fixed = round(sale / 10 ** power, 4)
            notes.append(f"sale value printed as {sale:,.2f}; {accepted:,.2f} cr of face at {price:g} cost {fixed:,.2f} cr, so BB's figure "
                         f"is 10^{power} out of its own unit")
            sale = fixed
        elif not price and ratio > 8 and bids and sale > 2 * bids:
            notes.append(f"sale value printed as {sale:,.2f} cr against {bids:,.2f} cr of bids, with no price to settle the unit; left unknown")
            sale = None
    return sale, price, notes
