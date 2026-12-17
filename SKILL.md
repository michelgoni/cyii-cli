---
name: cyii
description: Consulta consumo de agua, lecturas y facturas del Canal de Isabel II. Úsalo cuando pregunten por consumo de agua, facturas, lecturas del contador, fugas o desviaciones de facturación.
---

# cyii

Archiva y consulta el consumo de agua, las lecturas del contador y las facturas
del Canal de Isabel II en un SQLite local (`~/cyii-data/cyii.db`). El CLI es de
**solo lectura** contra el portal: consulta y descarga, nada más.

## Antes de nada

Ejecuta `cyii instruct --json`. Ahí está el mapa completo —comandos, opciones,
tipos de error, flujos y reglas— generado desde el propio parser. No memorices
comandos de esta página: si algo discrepa, manda `instruct`.

Pasa `--json` en **cada** comando: un único objeto en stdout, con `ok` y `data`
o `ok:false` y `error.type`. La prosa va a stderr. La tabla en texto puede
cambiar; el JSON no.

## Si tu cliente habla MCP

`cyii mcp` sirve cuatro herramientas de solo lectura por stdio: `consumption`,
`audit`, `leaks` y `contracts`. No usan red ni sesión y devuelven la misma
envoltura que `--json` (con `isError: true` al fallar). Arranca con
`{"command": "cyii", "args": ["mcp"]}`; no le pases `--json`.

## Cuándo usarlo

- Preguntan por su consumo de agua, sus facturas o sus lecturas.
- Quieren saber si hay una fuga por consumo nocturno.
- Quieren comparar lo facturado con lo que midió el contador.

Cuando no: pagos, altas, bajas o comunicar lecturas. El CLI no hace nada de eso
y no hay que fingir que sí.

## El único paso humano

La sesión del portal caduca sola, y rápido: **45-50 minutos**. Medido con el
navegador real tocando la zona privada cada 10 minutos: cinco pings correctos
dentro y la sesión se cerró igual. Es un tope del portal, no inactividad, así
que **ningún keepalive la mantiene**. La pauta es capturar y usar en el mismo
rato.

Con un Chrome con `--remote-debugging-port` y la sesión abierta, `cyii auth grab
[--cdp URL]` lee las cookies del dominio, las valida y las guarda sin copiar
nada. Es la vía para un agente que ya conduce un navegador. Sin depurador, queda
`cyii auth set`, que lee la cookie por stdin: **eso lo hace la persona, nunca
tú**, y jamás se pide ni se pega en el chat.

- `cyii auth status --json` antes de sincronizar: `valid:false` significa que
  hace falta una persona; no insistas.
- Exit 3 (`session_expired`): no reintentar. Pedir a la persona que abra sesión.
- Si vives en un servidor, comprueba `auth status --quiet` en un cron corto y
  sincroniza solo cuando haya sesión. Así la persona no tiene que avisar.

## Leer el JSON

`ok: true` significa que **el comando corrió**, no que los datos estén bien.

- `consumption`: si `complete` es `false`, el total es un **mínimo**; decirlo.
- `audit`: `complete:false` o `days_measured: 0` = factura sin verificar. `s/d`
  con `≥` delante solo aparece cuando lo medido ya supera lo facturado.
- `leaks`: `data: []` es **comprobado y limpio**. `insufficient:true` es "no se
  pudo juzgar"; manda `nights_consecutive` (tirada seguida), no
  `nights_with_data`.
- Sin archivo o sin facturas: `no_data` con exit 1, no un informe limpio.

## Flujo

1. `cyii sync --days 7` — archiva lo nuevo. Necesita sesión y red.
2. `cyii consumption --days 30` — suma el archivo. Sin red.
3. `cyii audit` — factura frente a consumo medido. Sin red.
4. `cyii leaks --days 14` — consumo nocturno continuo. Sin red.

Los pasos 2 a 4 funcionan sin sesión: si ya hay archivo, no hace falta molestar
a nadie para responder.

## Errores

| `type` | exit | Qué hacer |
|---|---|---|
| `no_data` | 1 | ejecutar `cyii sync` |
| `session_expired` | 3 | pedir a la persona que abra sesión; no reintentar |
| `cdp_unavailable` | 1 | abrir Chrome con `--remote-debugging-port`, o `auth set` |
| `rate_limited` | 5 | esperar 30 s y reintentar una vez |
| `unexpected_format` | 4 | contarlo: el portal cambió, no improvisar selectores |
| `usage` | 2 | corregir los argumentos |
| `ambiguous_contract` | 2 | elegir uno de `error.candidates` con `--contract` |
| `internal` | 1 | parar y contarlo |

## Privacidad

Nunca imprimas ni pegues la cookie, `session.json` ni el número de contrato
completo: resume con el alias (`cyii contract alias casa`). Los datos viven en el
disco del usuario; lo que preguntes viaja al proveedor del modelo.
