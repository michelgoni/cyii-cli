---
name: cyii
description: Consulta el consumo de agua, las lecturas del contador y las facturas del Canal de Isabel II desde un SQLite local. Úsalo cuando pregunten por consumo de agua, facturas, lecturas del contador, fugas o desviaciones del Canal de Isabel II.
---

# cyii

Archiva y consulta el consumo de agua, las lecturas del contador y las facturas
del Canal de Isabel II en un SQLite local (`~/cyii-data/cyii.db`). El CLI es de
**solo lectura** contra el portal: consulta y descarga, nada más.

## Antes de nada

Ejecuta `cyii instruct --json`. Ahí está el mapa completo —comandos, opciones,
tipos de error, el flujo y las reglas— generado desde el propio parser. No
memorices comandos de esta página.

Pasa `--json` en **cada** comando: es el contrato estable (un único objeto en
stdout, con `ok` y `data` o `error`). La tabla en texto puede cambiar; el JSON no.

## Cuándo usarlo

- El usuario pregunta por su consumo de agua, sus facturas o sus lecturas.
- Quiere saber si hay una fuga.
- Quiere comparar lo facturado con lo que midió el contador.

## Cuándo no usarlo

- Pagos, altas, bajas o comunicar lecturas: el CLI no lo hace.
- Si todavía no hay archivo, primero `cyii sync`, y eso necesita a una persona.

## El único paso humano

Con un Chrome abierto con `--remote-debugging-port` y la sesión del portal
iniciada, `cyii auth grab` lee las cookies del dominio, las valida y las guarda
sin copiar nada. Es la vía preferida para un agente que ya conduce un navegador.

Sin depurador, `cyii auth set` lee una cookie de sesión de stdin; la cookie sale
de Chrome. Un agente no puede capturarla. **Nunca pidas la cookie en el chat ni
la pegues**: pide a la persona que la capture y ejecute `pbpaste | cyii auth set`
en su terminal.

Con exit 3 (`type: session_expired`) no reintentes: pide una cookie nueva.

## Leer el JSON

`ok: true` significa que **el comando corrió**, no que los datos estén bien. Un
`audit` en verde puede traer 28 de 30 facturas con `days_measured: 0`: eso es
`complete: false`, no una factura verificada. Lo mismo con el `insufficient` de
`leaks`.

Un archivo sin facturas no es un `audit` limpio: es `no_data` con exit 1, igual
que `leaks` sin contratos. `leaks` emite la envoltura siempre, también al
fallar. Y un `--contract` que no casa con nada es `usage` (2), no una lista
vacía disfrazada de informe.

`nights_with_data` cuenta las noches con lectura de la ventana, seguidas o no;
`nights_consecutive` es la tirada seguida más larga y la que decide si se puede
juzgar.

Para "cuánto he consumido en N días" usa `cyii consumption --days N --json`;
no leas la base a mano. Si `complete` es `false`, el total es un **mínimo**,
porque faltan días, y hay que decirlo así.

Los JSON de `audit` y `leaks` contienen el **número de contrato**. Resume, no
reproduzcas la salida cruda en el chat: el número identifica el suministro de la
persona.

## Flujo

1. `cyii sync` — archiva lo nuevo. Necesita cookie y red.
2. `cyii consumption --days 30` — suma el consumo del archivo. Sin red.
3. `cyii audit` — factura frente a consumo medido. Sin red.
4. `cyii leaks` — consumo nocturno continuo. Sin red.

## Errores

| `type` | exit | Qué hacer |
|---|---|---|
| `no_data` | 1 | ejecutar `cyii sync` |
| `session_expired` | 3 | pedir a la persona una cookie nueva |
| `cdp_unavailable` | 1 | abrir Chrome con `--remote-debugging-port` y la sesión iniciada |
| `rate_limited` | 5 | esperar 30 s y reintentar una vez |
| `unexpected_format` | 4 | contarlo: el portal cambió |
| `usage` | 2 | corregir los argumentos |
| `ambiguous_contract` | 2 | elegir un contrato con `--contract` |
| `internal` | 1 | parar y contarlo |

## Privacidad

Los datos viven en el disco del usuario. Lo que preguntes viaja al proveedor del
modelo. Nunca imprimas ni pegues en el chat la cookie ni el contenido de
`session.json`.
