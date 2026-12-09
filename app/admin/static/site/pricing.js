// VanakkamIQ pricing page: the "What would you pay?" calculator. Prices come from the page (app/pricing.py).
(function () {
  "use strict";
  var calc = document.querySelector("[data-calc]");
  if (!calc) return;
  var p;
  try { p = JSON.parse(calc.getAttribute("data-pricing")); } catch (e) { return; }

  function q(sel) { return calc.querySelector(sel); }
  var inputs = { calls: q('[data-in="calls"]'), length: q('[data-in="length"]'), orders: q('[data-in="orders"]') };
  var outs = { calls: q('[data-out="calls"]'), length: q('[data-out="length"]'), orders: q('[data-out="orders"]') };
  var bill = {};
  calc.querySelectorAll("[data-bill]").forEach(function (el) { bill[el.getAttribute("data-bill")] = el; });

  function money(cents) {
    cents = Math.round(cents);
    var dollars = cents / 100;
    return cents % 100 === 0
      ? "$" + dollars.toLocaleString("en-US")
      : "$" + dollars.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function update() {
    var calls = Number(inputs.calls.value), length = Number(inputs.length.value), orders = Number(inputs.orders.value);
    if (orders > calls) { orders = calls; inputs.orders.value = calls; }
    outs.calls.textContent = calls.toLocaleString("en-US");
    outs.length.textContent = length + " min";
    outs.orders.textContent = orders.toLocaleString("en-US");

    var minutes = calls * length;
    var extraMinutes = Math.max(0, minutes - p.included_minutes);
    var minutesCents = Math.round(extraMinutes * p.minute_cents);
    var extraOrders = Math.max(0, orders - p.included_orders);
    var ordersCents = extraOrders * p.order_cents;
    var total = p.plan_cents + minutesCents + ordersCents;
    var over = total > p.limit_cents;

    bill.minutes.textContent = minutesCents ? money(minutesCents) : "Included";
    bill["minutes-label"].textContent = minutesCents
      ? "Extra minutes (" + Math.round(extraMinutes).toLocaleString("en-US") + " × " + money(p.minute_cents) + ")"
      : "Minutes (" + Math.round(minutes).toLocaleString("en-US") + " of " + p.included_minutes + " included)";
    bill.orders.textContent = ordersCents ? money(ordersCents) : "Included";
    bill["orders-label"].textContent = ordersCents
      ? "Extra orders (" + extraOrders.toLocaleString("en-US") + " × " + money(p.order_cents) + ")"
      : "Orders (" + orders + " of " + p.included_orders + " included)";
    // From the custom-price level up, suggest asking; beyond the plan's limit, it's a custom price.
    bill["custom-row"].hidden = total < p.custom_from_cents || over;
    bill["limit-note"].hidden = !over;
    bill.total.textContent = over ? "Custom" : money(total);
    bill.total.classList.toggle("is-custom", over);
  }

  Object.keys(inputs).forEach(function (k) { inputs[k].addEventListener("input", update); });
  update();
})();
