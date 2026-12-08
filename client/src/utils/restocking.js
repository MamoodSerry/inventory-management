// Budget-constrained restocking recommendation.
//
// Ranking: items whose demand trend is "increasing" come first (they are the
// most likely to stock out), then items with the largest shortfall, then SKU
// so the order is stable between renders.
//
// Fill: walk the ranked list and give each item as many units as the remaining
// budget allows, up to its shortfall. An item that cannot be fully covered gets
// a partial quantity, and the walk continues afterwards rather than stopping,
// because a cheaper item further down the list may still fit in what is left.

const TREND_RANK = { increasing: 0, stable: 1, decreasing: 2 }

// Money values are rounded to whole cents after every step so the running
// total here matches the server, which rounds each line and the sum to cents.
const toCents = amount => Math.round(amount * 100)

export function shortfallOf(forecast) {
  // Units of forecasted demand not covered by current demand. Items with
  // flat or falling demand have nothing to restock. On-hand stock is not
  // subtracted: forecast SKUs mostly have no inventory record, so this demo
  // treats the demand gap itself as the quantity to restock. The server
  // applies the same rule as the per-SKU quantity cap.
  return Math.max(0, forecast.forecasted_demand - forecast.current_demand)
}

export function rankForecasts(forecasts) {
  return forecasts
    .map(f => ({ ...f, shortfall: shortfallOf(f) }))
    .filter(f => f.shortfall > 0)
    .sort((a, b) =>
      (TREND_RANK[a.trend] ?? 1) - (TREND_RANK[b.trend] ?? 1) ||
      b.shortfall - a.shortfall ||
      a.item_sku.localeCompare(b.item_sku)
    )
}

// Cost of covering every shortfall: the most a budget could usefully be.
export function fullRestockCost(forecasts) {
  return rankForecasts(forecasts).reduce((sum, f) => sum + f.shortfall * f.unit_cost, 0)
}

// Returns one row per ranked item. Excluded items stay in the list (so the UI
// can offer to re-include them) but receive no quantity and no budget.
export function recommendRestock(forecasts, budget, excludedSkus = new Set()) {
  let remaining = budget
  const rows = rankForecasts(forecasts).map(f => {
    const excluded = excludedSkus.has(f.item_sku)
    // Divide in whole cents: both values are exact integers there, so the floor
    // is exact. Dividing dollar floats instead can land a hair below a whole
    // number (dropping a unit the budget covers), and rounding that ratio to
    // fix it can land above (granting a unit the budget doesn't cover, which
    // the server would then reject as over budget).
    const affordable = excluded ? 0 : Math.floor(toCents(remaining) / toCents(f.unit_cost))
    const quantity = Math.min(f.shortfall, affordable)
    const lineTotal = Math.round(quantity * f.unit_cost * 100) / 100
    remaining = Math.round((remaining - lineTotal) * 100) / 100
    return {
      ...f,
      excluded,
      quantity,
      lineTotal,
      partial: !excluded && quantity > 0 && quantity < f.shortfall,
      unfunded: !excluded && quantity === 0
    }
  })
  const total = Math.round(rows.reduce((sum, r) => sum + r.lineTotal, 0) * 100) / 100
  return { rows, total, remaining: Math.round((budget - total) * 100) / 100 }
}
