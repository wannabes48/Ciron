// Client-side copy of the server pricing engine (backend/catalog/pricing.py + sales.services.price_lines),
// used only while the till is offline. The server re-prices every queued sale when it syncs.
const WHOLESALE = new Set(["wholesale", "distributor"]);
const r2 = (v) => Math.round((Number(v) + Number.EPSILON) * 100) / 100;

function unitPrice(p, unit, kind) {
  const factor = unit ? Number(unit.factor) : 1;
  if (kind === "wholesale") {
    if (unit && unit.wholesale_price != null) return Number(unit.wholesale_price);
    if (p.wholesale_price != null) return r2(Number(p.wholesale_price) * factor);
  }
  if (unit && unit.retail_price != null) return Number(unit.retail_price);
  return r2(Number(p.retail_price) * factor);
}

export function quote(p, quantity, unitId, customer, saleType) {
  const unit = unitId ? p.units.find((u) => u.id === unitId) : null;
  const factor = unit ? Number(unit.factor) : 1;
  const q = Number(quantity);
  const base = q * factor;
  const category = customer?.category || "retail";
  if (customer) {
    const cp = p.customer_prices.find((x) => x.customer === customer.id && (x.unit || null) === (unit?.id || null));
    if (cp) return { price: Number(cp.price), rule: "customer", base };
  }
  const tiers = p.tiers.filter((t) => (t.unit || null) === (unit?.id || null) && Number(t.min_quantity) <= q
    && (!t.customer_category || t.customer_category === category));
  if (tiers.length) {
    const best = tiers.reduce((a, b) => (Number(b.min_quantity) > Number(a.min_quantity) ? b : a));
    return { price: Number(best.price), rule: "tier", base };
  }
  const wholesale = saleType === "wholesale" || WHOLESALE.has(category) || (p.wholesale_min_qty && base >= Number(p.wholesale_min_qty));
  const hasWholesale = p.wholesale_price != null || (unit && unit.wholesale_price != null);
  if (wholesale && hasWholesale) return { price: unitPrice(p, unit, "wholesale"), rule: "wholesale", base };
  return { price: unitPrice(p, unit, "retail"), rule: "retail", base };
}

/** Returns the same shape as POST /sales/price_preview/. */
export function priceCart({ cart, catalog, customer, saleType, saleDiscount = 0 }) {
  const s = catalog.settings;
  const inclusive = s.prices_include_vat;
  const effectiveType = saleType || (customer && customer.category !== "retail" ? "wholesale" : "retail");
  const lines = cart.map((l) => {
    const p = catalog.products.find((x) => x.id === l.product.id) || l.product;
    const qd = quote(p, l.quantity, l.unit, customer, effectiveType);
    const gross = r2(qd.price * Number(l.quantity));
    let discount = r2(Number(l.discount || 0));
    if (customer && Number(customer.discount_percent)) discount += r2(gross * Number(customer.discount_percent) / 100);
    discount = Math.min(discount, gross);
    const rate = !s.vat_registered || ["zero", "exempt"].includes(p.tax_type) ? 0 : Number(s.vat_rate);
    return { product: p.id, unit: l.unit, quantity: Number(l.quantity), base_quantity: qd.base, unit_price: qd.price, rule: qd.rule,
      gross, discount, net: gross - discount, rate };
  });
  const netTotal = lines.reduce((a, l) => a + l.net, 0);
  const sd = Math.min(r2(saleDiscount || 0), netTotal);
  let remaining = sd;
  lines.forEach((l, i) => {
    const share = Math.min(i === lines.length - 1 ? remaining : (netTotal ? r2(sd * l.net / netTotal) : 0), l.net);
    remaining -= share;
    const payable = l.net - share;
    l.tax = l.rate ? (inclusive ? r2(payable * l.rate / (100 + l.rate)) : r2(payable * l.rate / 100)) : 0;
    l.line_total = inclusive ? r2(payable) : r2(payable + l.tax);
    l.discount = r2(l.discount + share);
  });
  const totals = {
    subtotal: r2(lines.reduce((a, l) => a + l.gross, 0)),
    discount_total: r2(lines.reduce((a, l) => a + l.discount, 0)),
    sale_discount: sd,
    tax_total: r2(lines.reduce((a, l) => a + l.tax, 0)),
    total: r2(lines.reduce((a, l) => a + l.line_total, 0)),
  };
  return { sale_type: effectiveType, totals, lines, offline: true };
}
