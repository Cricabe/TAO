"""Build holders/ deliverables (README.md, CSVs) from the scans and ledgers."""
import csv, json, os, sys, collections
H = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[1]
STATS = json.loads(open(sys.argv[2]).read().strip().splitlines()[-1])  # last line of the account-scan log
PIN, PIN_HASH, DATE = STATS["block"], STATS["hash"], sys.argv[3]
tao = lambda rao: f"{rao/1e9:,.2f}"
rank = json.load(open(f"{H}/ranking_top500.json"))
labels = {}
for ex in json.load(open(f"{H}/dl/tmc_exchanges.json")):
    for a in ex["coldkeys"]: labels[a] = ex["exchange"].replace("\u2024", ".")
holders = [r for r in rank if not r["protocol"]]
top = holders[:10]
os.makedirs(f"{OUT}/ledgers", exist_ok=True)
with open(f"{OUT}/top100.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["puesto", "direccion", "etiqueta_explorador", "libre_tao", "reservado_tao", "stake_tao", "total_tao", "nonce"])
    for i, r in enumerate(holders[:100], 1):
        w.writerow([i, r["address"], labels.get(r["address"], ""), r["free"]/1e9, r["reserved"]/1e9, r["staked_tao"]/1e9, r["total"]/1e9, r["nonce"]])
with open(f"{OUT}/cuentas_protocolo.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["direccion", "libre_tao"])
    for r in rank:
        if r["protocol"]: w.writerow([r["address"], r["free"]/1e9])
L = ["# Top 10 tenedores de TAO", "",
     f"Foto de la cadena en el bloque **{PIN:,}** (`{PIN_HASH}`), {DATE}.", "",
     "Total = saldo libre + reservado + stake valorizado en TAO al precio de cada subnet en ese bloque.",
     "Se excluyen las cuentas del protocolo (ver al final).", "",
     "| # | Dirección | Etiqueta (explorador) | Libre | Stake | Total TAO |", "|---|---|---|---:|---:|---:|"]
for i, r in enumerate(top, 1):
    L.append(f"| {i} | `{r['address']}` | {labels.get(r['address'], 'sin etiqueta')} | {tao(r['free'])} | {tao(r['staked_tao'])} | {tao(r['total'])} |")
PREV = f"{H}/snap_9675844/ranking_top500.json"
if os.path.exists(PREV):
    old = [r for r in json.load(open(PREV)) if not r["protocol"]]
    oldpos = {r["address"]: (i, r["total"]) for i, r in enumerate(old, 1)}
    L += ["", "## Cambios desde la foto anterior (bloque 9.675.844, 2026-12-08)", "",
          "| # hoy | Dirección | # antes | Total antes | Total hoy | Cambio TAO |", "|---|---|---|---:|---:|---:|"]
    for i, r in enumerate(top, 1):
        p, t = oldpos.get(r["address"], (None, 0))
        L.append(f"| {i} | `{r['address'][:8]}…` | {p if p and p <= 500 else 'fuera del top 500'} | {tao(t)} | {tao(r['total'])} | {(r['total'] - t)/1e9:+,.2f} |")
    newset = {r["address"] for r in top}
    for i, r in enumerate(old[:10], 1):
        if r["address"] not in newset:
            L.append(f"\nSalió del top 10: `{r['address']}` (antes #{i}, {tao(r['total'])} TAO).")
L += ["", "## Historial por billetera", "",
      "Cada fila de `ledgers/<dirección>.csv` es un bloque donde cambió el saldo libre de la cuenta, desde su primer movimiento.", ""]
for i, r in enumerate(top, 1):
    a = r["address"]; sp = f"{H}/hist/{a}.summary.json"
    L += [f"### {i}. `{a}` — {labels.get(a, 'sin etiqueta')}", ""]
    if not os.path.exists(sp) or "taomarketcap" not in open(sp).read():
        L += ["Historial no reconstruido en esta corrida.", ""]; continue
    s = json.load(open(sp)); rows = [json.loads(x) for x in open(f"{H}/hist/{a}.ledger.jsonl")]
    with open(f"{OUT}/ledgers/{a}.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["bloque", "fecha_utc", "tipo", "delta_libre_tao", "saldo_libre_tao", "entradas", "salidas", "comisiones_tao", "llamadas", "hashes", "no_explicado_tao"])
        for x in rows:
            w.writerow([x["block"], x.get("timestamp") or "", x["kind"], x["delta_free"]/1e9, x["free_after"]/1e9,
                        "; ".join(f"{t['from']}:{t['amount']/1e9}" for t in x["transfers_in"]),
                        "; ".join(f"{t['to']}:{t['amount']/1e9}" for t in x["transfers_out"]),
                        x["fees"]/1e9, "; ".join(x["calls"]), "; ".join(str(e["hash"]) for e in x.get("extrinsics", [])), x["unexplained"]/1e9])
    src, dst = collections.Counter(), collections.Counter()
    for x in rows:
        for t in x["transfers_in"]: src[t["from"]] += t["amount"]
        for t in x["transfers_out"]: dst[t["to"]] += t["amount"]
    g = s["genesis_account"]
    L += [f"- Saldo en el bloque 0 (génesis de finney, 2023-03-20): {tao(g['free']) + ' TAO' if g else 'la cuenta no existía'}",
          f"- Primer movimiento: bloque {s['first_change_block']:,} ({(s.get('first_change_time') or '')[:10]}); último: bloque {s['last_change_block']:,}",
          f"- Bloques con cambio de saldo: {s['change_blocks']:,}",
          f"- Transferencias recibidas: {tao(s['total_transfer_in'])} TAO; enviadas: {tao(s['total_transfer_out'])} TAO",
          f"- Suma de cambios = saldo final en cadena: {'sí' if s['reconciles'] else 'NO'}; filas sin explicar por eventos: {s['rows_with_unexplained_delta']}; bloques sin decodificar: {s['rows_with_decode_errors']}", ""]
    for title, c in (("Principales orígenes", src), ("Principales destinos", dst)):
        if c:
            L += [f"{title}:", ""] + [f"- `{k}` ({labels.get(k, 'sin etiqueta')}): {tao(v)} TAO" for k, v in c.most_common(5)] + [""]
    L += [f"Detalle: [`ledgers/{a}.csv`](ledgers/{a}.csv)", ""]
prot = [r for r in rank if r["protocol"]][:5]
L += ["## Cuentas del protocolo (excluidas)", "",
      "Cuentas sin llave privada, controladas por la lógica de la cadena (su clave pública empieza con `modl`). Guardan el TAO en stake y las reservas de las subnets; contarlas duplicaría el stake de los tenedores.", "",
      "| Dirección | TAO |", "|---|---:|"] + [f"| `{r['address']}` | {tao(r['free'])} |" for r in prot]
L += ["", "## Método", "",
      f"1. Se leyeron todas las cuentas (`System.Account`, {STATS['accounts']:,}) y todas las posiciones de stake en el bloque fijado, directo de un nodo archivo. Suma de saldos libres + reservados: {STATS['sum_free_tao'] + STATS['sum_reserved_tao']:,.2f} TAO; `Balances.TotalIssuance`: {STATS['balances_total_issuance_tao']:,.2f} TAO.",
      "2. Historial: se consultó el saldo de cada billetera cada 20.000 bloques desde el bloque 0 y se buscó por bisección cada bloque donde cambió.",
      "3. Los eventos de cada uno de esos bloques se tomaron de la API pública de taomarketcap y se cruzaron con el cambio de saldo leído de la cadena.", "",
      "## Límites", "",
      "- Las etiquetas (Binance, Kraken, Coinbase…) vienen del explorador taomarketcap; no están verificadas en cadena. \"Sin etiqueta\" significa que el explorador no la identifica.",
      "- \"Génesis\" es el bloque 0 de la cadena actual (finney, 2023-03-20). La cadena anterior (nakamoto) no se analizó.",
      "- Si un saldo cambió y volvió exactamente al mismo valor dentro de un intervalo de 20.000 bloques, ese par de movimientos no aparece.",
      "- El historial cubre el saldo libre. Los cambios de stake que no tocan el saldo libre (recompensas) no generan filas.",
      "- El stake se valoriza al precio spot de cada subnet; venderlo todo daría menos por deslizamiento.", ""]
open(f"{OUT}/README.md", "w").write("\n".join(L))
print("ok", len(top))
