"""Motor de precios determinístico. La IA propone conceptos y valores; aquí se calculan los totales."""


def money(v):
    v = round(v or 0)
    s = "{:,.0f}".format(abs(v)).replace(",", ".")
    return ("-$" if v < 0 else "$") + s


def pct(v):
    if abs(v - round(v)) < 1e-9:
        return "%d%%" % round(v)
    return ("~%.2f%%" % v).replace(".", ",")


def _value(item, rate):
    if item.get("valor"):
        return float(item["valor"])
    horas = float(item.get("horas") or 0)
    return round(horas * rate)


def compute(content, iva_rate=19.0, hourly_rate=166000.0):
    iva = iva_rate / 100.0
    lines = []
    for i, it in enumerate(content.get("inversion", []), 1):
        val = _value(it, hourly_rate)
        lines.append(dict(it, n=i, value=val, value_fmt=money(val)))
    subtotal = sum(l["value"] for l in lines)
    tax = round(subtotal * iva)
    total = subtotal + tax

    optional = []
    for it in content.get("opcionales", []):
        val = _value(it, hourly_rate)
        optional.append(dict(it, value=val, value_fmt=money(val)))

    # ---- plan de pagos: los valores se redondean a pesos y la última cuota absorbe la diferencia
    pp = content.get("plan_pagos") or {}
    rows = []
    if pp.get("modo") == "hitos" and pp.get("hitos"):
        parts = [(h.get("hito") or "Hito", float(h.get("pct") or 0)) for h in pp["hitos"]]
    else:
        ant = float(pp.get("anticipo_pct") or 0)
        n = int(pp.get("cuotas") or 0)
        parts = []
        if ant:
            parts.append(("Pago inicial — Firma del contrato", ant))
        if n:
            each = (100.0 - ant) / n
            parts += [("Cuota mensual %d (Mes %d)" % (k, k), each) for k in range(1, n + 1)]
        elif not ant:
            parts = [("Pago único", 100.0)]
    acc_base = acc_tax = 0
    for idx, (label, p) in enumerate(parts):
        last = idx == len(parts) - 1
        base = subtotal - acc_base if last else round(subtotal * p / 100.0)
        t = tax - acc_tax if last else round(tax * p / 100.0)
        acc_base += base
        acc_tax += t
        rows.append({"n": idx + 1, "label": label, "pct": pct(p), "base": money(base),
                     "tax": money(t), "total": money(base + t), "base_value": base})
    pct_sum = sum(p for _l, p in parts)

    support = []
    for it in content.get("soporte", []):
        val = _value(it, hourly_rate)
        support.append(dict(it, value=val, value_fmt=money(val)))
    sup_sub = sum(s["value"] for s in support)
    sup_tax = round(sup_sub * iva)

    return {
        "lines": lines, "subtotal": subtotal, "tax": tax, "total": total,
        "subtotal_fmt": money(subtotal), "tax_fmt": money(tax), "total_fmt": money(total),
        "iva_label": "IVA (%s%%)" % ("%g" % iva_rate),
        "optional": optional, "optional_total_fmt": money(sum(o["value"] for o in optional)),
        "payments": rows, "payments_pct_ok": abs(pct_sum - 100.0) < 0.01, "payments_pct_sum": pct_sum,
        "support": support, "support_sub": sup_sub, "support_sub_fmt": money(sup_sub),
        "support_tax_fmt": money(sup_tax), "support_total_fmt": money(sup_sub + sup_tax),
    }
