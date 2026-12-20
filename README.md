# TAO

Billetera TAO (Bittensor) de autocustodia por línea de comandos, con swaps por
ChangeNOW y herramientas para medir si hacer scalping conviene.

## Lo primero: el scalping por ChangeNOW pierde plata

Medido el 2026-12-08 con cotizaciones públicas de ChangeNOW y velas de Binance:

| Dato | Valor |
|---|---|
| Costo de una ida y vuelta TAO → stablecoin → TAO (1–20 TAO, mejores pares) | 1,5 % – 2,6 % |
| Misma ida y vuelta por USDT-TRC20 | ~3,3 % |
| Demora por tramo, a tasa flotante | 1 – 15 min |
| Movimiento mediano de TAO en 15 min (últimos 30 días) | ~0,26 % |
| Ventanas de 15 min que se movieron más de 2,4 % | 0,47 % |
| Tasa de acierto necesaria con +3 % / −2 % y costo 2,4 % | 89 % |

El costo de cada operación es unas diez veces el movimiento típico del precio.
Además:

- **ChangeNOW no es un DEX.** Es un servicio de intercambio operado por una
  empresa (CHN Group LLC). No custodia tu saldo, pero puede retener un swap por
  revisión AML/KYC el tiempo que estime.
- Los exchanges con libro de órdenes cobran ~0,1 % por lado (Binance, KuCoin,
  Gate, Bitget): entre 7 y 15 veces menos por ida y vuelta. Aun así, los
  estudios sobre day trading muestran que la gran mayoría pierde.

Puedes repetir estas mediciones tú mismo, sin mover fondos:

```
tao-wallet costo --monto 10          # costo real de ida y vuelta, hoy
tao-wallet historia                  # movimientos históricos vs. costo
tao-wallet meta --capital 10 --objetivo 100
tao-wallet simular                   # scalping en papel con cotizaciones reales
```

## Instalación

Requiere Python 3.10 o superior (Linux o macOS; en Windows, WSL).

```
pip install '.[wallet]'
```

Sin `[wallet]` funcionan las cotizaciones, el análisis y `saldo`. Crear
billeteras y enviar necesita la librería oficial `bittensor`, fijada en la
versión 11.3.8.

## Billetera

Ejecuta esto **en tu propio equipo**, no en un servidor compartido.

```
tao-wallet crear --nombre principal   # muestra la frase semilla UNA vez
tao-wallet direccion --nombre principal
tao-wallet saldo --nombre principal
tao-wallet enviar --nombre principal --a 5... --monto 0.1
tao-wallet importar --nombre recuperada
```

- La llave queda cifrada con tu contraseña en `~/.bittensor/wallets/<nombre>/`,
  en el mismo formato que `btcli` (puedes usar ambas herramientas).
- La frase semilla es el único respaldo. No se guarda en ningún archivo.
- Antes de firmar, `enviar` muestra destino, monto, comisión y saldo, pide
  escribir `ENVIAR`, y comprueba que la transacción armada contiene exactamente
  ese destino y ese monto. Envía una sola vez; si no puede confirmar el
  resultado lo dice, en vez de reintentar.

## Swaps reales por ChangeNOW

Necesitan una API key gratuita (`export CHANGENOW_API_KEY=...`).

```
tao-wallet cotizar 5 tao usdtbsc
tao-wallet vender  --monto 5 --por usdtbsc --recibir-en 0x...
tao-wallet comprar --monto 500 --con usdtbsc
tao-wallet estado <id> --seguir
```

Cada swap se anota en `~/.taowallet/swaps.jsonl` antes de depositar.

## Límites conocidos

- Las transferencias y los swaps reales **no se han ejecutado con fondos**. Se
  probó todo hasta la firma: la transacción se arma y se firma contra la red
  real con una llave sin fondos, y el propio nodo la valida sin ejecutarla
  (responde "sin fondos", no "firma inválida"). Verificado el 2026-12-20 con el
  runtime 600 de la red y `bittensor` 11.3.8 (también funciona con 11.3.15).
  Haz la primera operación con un monto pequeño.
- La herramienta no puede validar direcciones de otras redes (la dirección
  donde recibes USDT, por ejemplo).
- Nada aquí es asesoría financiera.

## Desarrollo

```
pip install -e '.[wallet,dev]'
python -m pytest -q
TAOWALLET_LIVE=1 python -m pytest -q tests/test_live.py   # solo lectura
```

## Mayores tenedores de TAO

Ver [`holders/`](holders/): los 10 mayores tenedores, sus billeteras y su
historial de movimientos reconstruido desde la cadena.
