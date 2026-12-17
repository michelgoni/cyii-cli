# cyii

![tests](https://github.com/michelgoni/cyii-cli/actions/workflows/tests.yml/badge.svg)

Archiva tu consumo de agua, tus lecturas del contador y tus facturas del Canal
de Isabel II en tu propio disco, y te deja hacer preguntas sobre ese histórico
desde la terminal.

Un comando baja los datos de la Oficina Virtual; otro compara cada factura con
el consumo que realmente midió el contador; otro busca fugas por el consumo
nocturno. Todo queda en un SQLite local que es tuyo.

## Qué es y qué no es

Sí:

- archiva **consumo diario y horario**, lecturas y **facturas en PDF**;
- compara facturas con consumo medido y marca desviaciones de más del 5 %;
- detecta consumo nocturno continuo, que es como se ve una fuga;
- funciona sin conexión una vez archivado, y exporta en JSON para tus scripts;
- es de solo lectura del portal, y eso es una promesa: consulta y descarga,
  nada más.

No:

- no paga facturas, no tramita nada, no comunica lecturas, no da de alta ni de
  baja contratos;
- no guarda tu contraseña (no la pide nunca);
- no es un proyecto oficial del Canal de Isabel II (ver el aviso legal).

## Requisitos

- **Python 3.9 o superior**.
- macOS o Linux. Windows no se prueba, así que no se promete.
- **Cero dependencias**: solo la biblioteca estándar. No hay nada que compilar
  ni que instalar aparte, y el certificado intermedio que el portal no envía ya
  viaja dentro del paquete.

## Instalación

Con [pipx](https://pipx.pypa.io), que lo deja aislado:

```bash
pipx install git+https://github.com/michelgoni/cyii-cli
cyii --version
```

O desde el checkout, sin instalar nada:

```bash
git clone https://github.com/michelgoni/cyii-cli
cd cyii-cli
bin/cyii --version
```

## Primer uso: la cookie, en cuatro pasos

La Oficina Virtual es Liferay con un portlet de login protegido por reCAPTCHA
Enterprise invisible. Automatizar ese login es frágil y, además, va contra la
idea del proyecto: el CLI no te pide la contraseña, solo reutiliza la sesión que
ya tienes abierta en Chrome.

1. Abre <https://oficinavirtual.canaldeisabelsegunda.es> en Chrome e inicia
   sesión como siempre.
2. `⌥⌘I` (DevTools) → pestaña **Network** → recarga la página → haz clic en
   cualquier petición al dominio.
3. En **Request Headers**, copia el valor **entero** de la cabecera `Cookie`.
4. En la terminal:

   ```bash
   pbpaste | cyii auth set        # instalado con pipx
   pbpaste | bin/cyii auth set    # desde el checkout
   cyii auth status
   ```

La primera orden valida la cookie contra el portal **antes** de guardarla: si no
abre la zona privada, no escribe nada y sale con código 3. La segunda responde
`sesión válida`.

### Sin copiar nada: `auth grab`

Si prefieres no tocar DevTools, arranca Chrome con el depurador abierto y deja
que el CLI lea la cookie por el protocolo de DevTools:

```bash
# macOS: cierra Chrome del todo antes, o el flag se ignora
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --remote-debugging-port=9222

# Linux
google-chrome --remote-debugging-port=9222

cyii auth grab          # --cdp URL si el puerto es otro
```

Ese Chrome tiene que ser el que tiene la sesión del portal abierta. `grab` pide
las cookies del dominio del portal, se queda solo con las suyas, las valida
contra la zona privada y las guarda igual que `auth set`. Nunca imprime su
valor, y si ese Chrome no tiene sesión sale con 3 sin escribir nada. Es el
camino que usan los agentes que ya conducen un navegador.

La sesión se guarda en `~/Library/Application Support/cyii/session.json` con
permisos `0600` (en Linux, `~/.config/cyii/`).

**La sesión tiene tope, y tocarla no la alarga.** Medido el 2026-12-10 con el
navegador real cargando la zona privada cada 10 minutos: viva a las 09:40,
09:50, 10:00, 10:10 y 10:20, y caída a las 10:30. Son 45-50 minutos de vida con
cinco pings correctos dentro, así que ni el ping ni la navegación cuentan como
actividad: el portal cierra la sesión por su cuenta. La pauta que funciona es
capturar y usar en el mismo rato. `auth status` dice si la que tienes sigue viva.

Como el portal publica con horas de retraso, **un login al día basta** para que
el archivo diario no tenga agujeros: lo de ayer llega completo con el login de
hoy. Las últimas horas del propio día son lo único que queda a medias, y lo
arregla el login siguiente.

## Recorrido completo, de cero a tu consumo

Todos los números de esta sección salen de un archivo inventado: contrato
ficticio, dirección ficticia y facturas ficticias, generadas con
`python3 scripts/demo_home.py`. Lo que se enseña es la forma de la salida y el
orden de los comandos, no el consumo de nadie.

```bash
pipx install git+https://github.com/michelgoni/cyii-cli
cyii --version                      # cyii 0.6.0

# 1. La sesión del portal: dura alrededor de 50 minutos, así que va primero
cyii auth grab                      # la lee de un Chrome con el depurador abierto
# o, si prefieres dársela tú:
pbpaste | cyii auth set

# 2. Archivar contratos, consumo y facturas nuevas
cyii sync --days 30

# 3. Preguntar, sin red y sin sesión, sobre lo ya archivado
cyii consumption --days 30
cyii audit
cyii leaks --days 14
```

A partir de ahí todo funciona sin conexión. Estas son las tres preguntas de
siempre y lo que responde cada comando.

### ¿Cuánto he gastado?

`--breakdown` baja al detalle diario; los días sin lectura salen con `—`.

![Salida de cyii consumption y de cyii consumption --breakdown](docs/img/consumo.png)

### ¿Me han facturado lo que midió el contador?

Una fila por factura, con los m³ facturados, los medidos y la desviación. `s/d`
significa que faltan lecturas para ese periodo y no se inventa nada.

![Salida de cyii audit](docs/img/auditoria.png)

### ¿Tengo una fuga?

Mira el consumo mínimo de las horas de la madrugada. Sin siete noches seguidas
de lectura no se puede juzgar, y el JSON lo dice en vez de callarse:

```console
$ cyii leaks --days 14
{"data": [{"alias": "casa", "contract": "999999999", "insufficient": true,
           "nights_consecutive": 3, "nights_with_data": 3}], "ok": true}
```

Con datos suficientes y sin fuga, `data` sale vacío: `{"data": [], "ok": true}`.
Eso es **comprobado y limpio**, no un fallo.

### ¿Y desde un script?

Todos los comandos aceptan `--json`: un solo objeto en la salida, con `ok` y
`data` o con `error.type`. Los detalles, en [Para scripts y
agentes](#para-scripts-y-agentes).

![cyii consumption --json pasado por json.tool](docs/img/json.png)

## Comandos

Todos aceptan `--json`, antes o después del subcomando: una sola salida JSON,
legible por máquina. Ver [Para scripts y agentes](#para-scripts-y-agentes).

| Comando | Qué hace |
|---|---|
| `cyii guide` | Explica el CLI entero sin conexión: qué hace, la cookie en cuatro pasos, el flujo y los códigos de salida. |
| `cyii auth status [--quiet]` | Dice si la cookie guardada sigue viva (`--quiet`: calla si está bien). |
| `cyii auth set` | Lee una cookie de stdin, la valida y la guarda. |
| `cyii auth grab [--cdp URL]` | Lee la cookie de un Chrome con el depurador abierto, la valida y la guarda. |
| `cyii sync [--days N] [--json] [--quiet] [--force]` | Archiva contratos, los últimos `N` días de consumo (2 por defecto) y las facturas nuevas. |
| `cyii consumption [--days N] [--contract ID\|ALIAS] [--breakdown] [--json]` | Suma el consumo archivado de los últimos `N` días (30 por defecto). Sin red. |
| `cyii audit [--contract ID] [--json]` | Compara cada factura con el consumo medido de su periodo. |
| `cyii leaks [--days 14] [--json]` | Busca consumo nocturno continuo (posible fuga). |
| `cyii contract alias [NOMBRE] [--contract ID\|ALIAS] [--clear]` | Pone un nombre corto a un contrato (`casa`) para no ver el número; con `--clear` lo borra. |
| `cyii debug dump --page consumo\|facturas --out DIR` | Guarda el HTML (y el CSV) tal cual llega, para diagnóstico. |
| `cyii mcp` | Servidor MCP por stdio con cuatro herramientas de solo lectura sobre el archivo local (`consumption`, `audit`, `leaks`, `contracts`). Sin red y sin sesión. |

Un `sync` normal:

```console
$ cyii sync --days 7
1 contrato, 48 lecturas nuevas, 1 factura nueva, 0 huecos
```

El portal sirve el día en curso a medias, así que `sync` vuelve a mirar los
**tres últimos días** y corrige lo que haya crecido: un día sincronizado a
media mañana se completa solo en la siguiente pasada. Repetirlo en seguida
sigue sin cambiar nada. Los días más antiguos no se reescriben nunca salvo
con `--force`.

### Cuánto he consumido

`cyii consumption` suma el archivo sin tocar la red ni la sesión: es la forma
de responder "¿cuánta agua he gastado este mes?" desde la terminal o desde un
agente.

```console
$ cyii consumption --days 14
periodo   21/11/2026 - 04/12/2026  (14 días)
total     1,787 m³
media     0,128 m³/día
14 días con dato, 0 sin dato
```

Con `--breakdown` añade el desglose diario y marca los huecos con `—`. Si hay
más de un contrato hay que elegir con `--contract casa`. En JSON, `complete`
dice si el total es exacto: cuando faltan días, el total es un **mínimo**, no
la cifra final.

La auditoría de facturas compara los m³ facturados con la suma del consumo
archivado de ese periodo:

```console
$ cyii audit
periodo                  m³ facturados  m³ medidos  desviación  estimada
01/01/2027 - 10/01/2027           2,00        2,20     +10,0 %        no
02/11/2026 - 31/12/2026           5,00           —         s/d        sí
2 facturas, 1 con desviación > 5,0 %, 1 sin lecturas suficientes
```

`s/d` significa que no hay lecturas suficientes para ese periodo: sin el
periodo completo no se inventa una desviación. Las lecturas estimadas se marcan
siempre.

Si el archivo aún no tiene facturas, `cyii audit` no finge un informe vacío:
sale con 1 y `type: no_data`. Y un `--contract` que no casa con ningún
contrato ni con ninguna factura es un error de uso (2), no un informe limpio.

Hay días que el portal no sirve (el contador no comunicó) y el CLI no los
rellena con estimaciones. En ese caso solo se marca lo que sigue siendo
demostrable: **sobreconsumo facturado**, porque lo ya medido supera lo facturado
y los días que faltan solo pueden subir la cifra. Esa desviación aparece con
`≥` (`≥ +41,2 %`). Un defecto de facturación con huecos no se marca nunca.

Fugas: el mínimo horario entre las 02:00 y las 05:00 de cada día. Si no baja de
0,005 m³ durante 7 días seguidos, hay agua corriendo con nadie usándola:

```console
$ cyii leaks --days 14
{"ok": true, "data": [{"contract": "999999999", "alias": "casa", "days_flagged": 9, "first_day": "2026-11-21", "last_day": "2026-11-29", "night_avg_m3": 0.012, "insufficient": false}]}
```

Un `data` vacío significa **comprobado y limpio**. Si al contrato le falta una
semana completa de noches con lectura, el CLI no adivina: devuelve un objeto con
`"insufficient": true`, `nights_with_data` (noches con lectura en la ventana,
seguidas o no) y `nights_consecutive` (la tirada seguida más larga), para que se
sepa que ese contrato no se pudo juzgar y por qué.

Si le pones nombre con `cyii contract alias casa`, tanto `leaks` como
`audit --contract casa` lo usan en lugar del número.

### Las horas del consumo son las del contador, no las del grifo

El portal etiqueta cada lectura horaria con la hora a la que leyó el contador,
no con la hora a la que corrió el agua: el cubo `22:00` contiene el consumo de
**21:00 a 22:00**. Comprobado con datos reales: una llegada a casa a las 21:05
aparece en el cubo `22:00`, no en el `21:00`.

Dos consecuencias, ambas pequeñas: para leer un cubo como hora de reloj hay que
restarle una hora, y el total diario incluye el agua de 23:00 a 24:00 del día
anterior. No afecta a la auditoría de facturas, que compara periodos de
semanas, ni a `cyii leaks`, que mira las 02:00–05:00.

## Huecos en el archivo

El portal no siempre tiene los datos, y un hueco no es un cero. El caso
comprobado: en agosto de 2026 el portal sirve el consumo normal del 15 al 18, se
corta a media mañana del 18 y **del 19 de agosto al 2 de septiembre no devuelve
ni una fila**; reanuda el 3. La misma petición sobre un periodo vecino (3–9 de
septiembre) trae el CSV completo, así que el filtro, el contrato y la sesión son
correctos: lo que falta es el dato dentro del portal. La retención no lo
explica, porque el 15–18 de agosto es aún más antiguo y sí se sirve.

El CLI nunca rellena un hueco con estimaciones:

- `cyii sync` archiva lo que llega y no inventa el resto (cuenta los huecos en
  su resumen);
- `cyii audit` marca esos periodos como `s/d`, con los días medidos frente a los
  esperados;
- `cyii leaks` devuelve
  `{"insufficient": true, "nights_with_data": N, "nights_consecutive": M}` cuando
  no hay una semana completa de noches.

Cero es agua que no corrió; hueco es agua que no se sabe.

## Para scripts y agentes

`--json` vale en cualquier posición (`cyii --json audit` y `cyii audit --json`
son lo mismo) y deja **exactamente un objeto JSON en stdout**, también cuando
algo falla: un comando o una opción que no existe responde `usage` con 2, no
un stdout vacío. La prosa humana se va a stderr.

Éxito y fallo tienen la misma forma:

```json
{"ok": true, "data": {"tolerance_pct": 5.0, "invoices": []}}
{"ok": false, "error": {"type": "session_expired", "message": "sesión caducada", "retryable": false, "human_fix": "captura una cookie nueva del navegador y ejecuta: pbpaste | cyii auth set"}}
```

Los códigos de salida no cambian; `error.type` los afina para que no haya que
leer el mensaje. Un código 1 puede ser `no_data` (te falta `cyii sync`) o
`internal` (falló el disco), y solo el tipo los distingue.

| `type` | exit | `retryable` | Qué hace el agente |
|---|---|---|---|
| `internal` | 1 | no | parar y contarlo |
| `no_data` | 1 | no | ejecutar `cyii sync` |
| `usage` | 2 | no | corregir los argumentos |
| `ambiguous_contract` | 2 | no | elegir un `candidates` y pasar `--contract` |
| `session_expired` | 3 | no | pedir a la persona una cookie nueva |
| `unexpected_format` | 4 | no | contarlo: el portal cambió |
| `rate_limited` | 5 | sí | esperar 30 s y reintentar |

`leaks` es JSON por naturaleza: emite la envoltura siempre, en éxito y en fallo,
y `--json` no cambia nada. `auth status --json` responde
`{"valid": true, "captured_at": ...}`.

Cambio incompatible en 0.2.0: la carga útil de `sync`, `audit` y `leaks` vive
ahora dentro de `data`.

0.2.1 cierra huecos del contrato: `audit` sobre un archivo sin facturas es
`no_data` (antes un `ok: true` vacío), un `--contract` desconocido es `usage`,
los errores de argumentos respetan `--json`, un CSV roto sale con 4 y `leaks`
añade `nights_consecutive` a los avisos de datos insuficientes.

0.2.2 arregla dos cosas: `sync` completa los días parciales de los últimos
tres días (antes el consumo de la mañana quedaba congelado para siempre), y
`cyii --json --version` responde un objeto JSON en vez de texto.

0.3.0 añade `cyii consumption`, el comando que faltaba para preguntar cuánto
se ha consumido en un rango sin abrir la base a mano.

0.4.0 añade `cyii auth grab`, que lee la cookie de un Chrome con el depurador
abierto y la valida sin copiar cabeceras a mano, y cierra el único agujero con
impacto serio de la auditoría: las URLs que salen del HTML del portal (CSV, PDF
y `action` de los formularios) solo se siguen si son `https` en el dominio del
portal.

0.5.0 sigue la rotación de cookies. El portal emite a veces un
`Set-Cookie` con un `JSESSIONID` nuevo y el cliente lo tiraba, así que la copia
en disco quedaba muerta mientras la sesión del servidor seguía viva; se veía
igual que una sesión caducada. Ahora el transporte cambia al valor nuevo en
mitad de la ejecución y lo guarda en `session.json` (0600), sin escribir nunca
el valor en la salida.

0.6.0 añade `cyii mcp`, un servidor MCP por stdio con cuatro herramientas de solo
lectura sobre el archivo (`consumption`, `audit`, `leaks` y `contracts`), sin red
ni sesión; y `SECURITY.md`, con el modelo de seguridad y la vía para avisar de un
fallo. Las consultas de solo lectura pasan a `queries.py` y las comparten la CLI y
el MCP.

## Uso desde un agente (Hermes, OpenClaw, Claude Code…)

Esto está pensado para que lo conduzca un agente y la persona solo tenga que
abrir la sesión del portal. Nada de esto requiere leer el código.

### Las piezas

| Pieza | Para qué | Dónde |
|---|---|---|
| `cyii instruct --json` | el mapa vivo: comandos, opciones, tipos de error, flujos y reglas | lo genera el propio parser, ~5 KB, sin red ni sesión |
| [`SKILL.md`](SKILL.md) | cuándo usarlo, cómo leer el JSON y qué no hacer nunca | raíz del repo, listo para copiar |
| [`docs/agent/tool.json`](docs/agent/tool.json) | la misma cosa como definición de función (JSON Schema) | para frameworks que registran herramientas |
| `cyii mcp` | servidor MCP por stdio con `consumption`, `audit`, `leaks` y `contracts` | el mismo binario, sin red ni sesión |

Empieza siempre por `instruct`: se genera desde el parser, así que no puede
quedarse desfasado de los comandos reales. No deduzcas opciones de este README,
están ahí.

```bash
pipx install "git+https://github.com/michelgoni/cyii-cli@v0.6.0"   # versión fijada
cyii --version          # cyii 0.6.0
cyii instruct --json    # el mapa completo
```

### Hermes

Copia la skill a su directorio y la carga cuando el tema aparezca:

```bash
mkdir -p ~/.hermes/skills/cyii && cp SKILL.md ~/.hermes/skills/cyii/SKILL.md
```

Y para que no tengas que avisar cuando archiva, un vigilante que solo hable
cuando haya algo que decir (cron cada 5 minutos):

```sh
#!/bin/sh
# ~/.hermes/scripts/cyii_autosync.sh — silencio si no hay sesión
cyii auth status --quiet 2>/dev/null || exit 0
cyii sync --days 7 --json >/dev/null 2>&1 || exit 0
```

La razón de mirar antes de sincronizar está en [La sesión, el único paso
humano](#la-sesión-el-único-paso-humano): dura alrededor de 50 minutos, así que
el agente no debe disparar `sync` a ciegas ni reintentar un exit 3.

### OpenClaw, OpenCode y los que leen `.agents/`

El repo trae `.agents/skills/cyii/SKILL.md` como enlace a `SKILL.md`, así que
basta apuntar el agente al repo. Para los que prefieren instrucciones de
proyecto, [`AGENTS.md`](AGENTS.md) es el contrato corto.

### Cualquier framework con function calling

Registra [`docs/agent/tool.json`](docs/agent/tool.json) tal cual: una función
`cyii` con `command` obligatorio y parámetros opcionales (`days`, `contract`,
`breakdown`, `alias`, `quiet`, `cdp_url`). Dentro lleva `x-cyii` con los códigos
de salida y lo que no se debe hacer, para que el prompt del agente no tenga que
adivinarlo.

Si prefieres no registrar herramienta y llamar por shell, el contrato es el
mismo: `cyii <command> --json` y leer `ok` / `error.type`.

### MCP (stdio)

Si tu cliente habla MCP, no hace falta envolver la CLI: `cyii mcp` sirve las
consultas archivadas por stdio, con JSON-RPC 2.0 y solo la biblioteca estándar.

```json
{"mcpServers": {"cyii": {"command": "cyii", "args": ["mcp"]}}}
```

Cuatro herramientas, todas de solo lectura, sin red y sin sesión:

| Herramienta | Qué devuelve |
|---|---|
| `consumption` | Suma de los últimos `days` días, con la media y los huecos (`complete:false` = total mínimo). `breakdown` añade el día a día. |
| `audit` | Cada factura frente al consumo medido de su periodo, con las desviaciones de más del 5 %. |
| `leaks` | Consumo nocturno continuo; lista vacía es comprobado y limpio, `insufficient:true` es que no se pudo juzgar. |
| `contracts` | Los contratos archivados con su alias, para saber qué pasar en `contract`. |

Cada herramienta responde en `content[0].text` la misma envoltura que
`cyii <command> --json` (`ok` y `data`, u `ok:false` y `error.type`), y marca
`isError: true` cuando la consulta falla. Sin archivo, la respuesta es `no_data`;
el agente no tiene que ejecutar `sync` para consultar lo ya archivado. Los JSON
llevan el número de contrato: resúmelos con el alias.

`--json` no aplica a `mcp`: stdout es el canal del protocolo y no lleva ninguna
envoltorio extra.

### El bucle que funciona

```text
1. cyii instruct --json              # una vez por sesión de agente
2. cyii auth status --json           # valid:false -> pide a la persona que abra sesión
3. cyii sync --days 7 --json         # solo con sesión; exit 3 no se reintenta
4. cyii consumption --days 30 --json # sin red
   cyii audit --json                 # sin red
   cyii leaks --days 14 --json       # sin red
```

Los pasos 4 no tocan la red: si ya hay archivo, un agente puede responder sin
sesión ninguna. Lo único que necesita a una persona es el paso 2 cuando la
sesión ha caducado.

### El contrato

Con `--json`, stdout lleva **un único objeto** y la prosa va a stderr. El JSON
es estable; la tabla en texto no.

```json
{"ok": true,  "data": {...}}
{"ok": false, "error": {"type": "...", "message": "...", "retryable": false, "human_fix": null}}
```

Qué hacer con cada fallo:

| exit | `error.type` | Acción |
|---|---|---|
| 1 | `internal` | parar y contar el fallo |
| 1 | `no_data` | ejecutar `cyii sync` |
| 1 | `cdp_unavailable` | arrancar Chrome con `--remote-debugging-port` o usar `auth set` |
| 2 | `usage`, `ambiguous_contract` | corregir argumentos, o elegir con `--contract ID` |
| 3 | `session_expired` | **no reintentar**: pedir una cookie nueva |
| 4 | `unexpected_format` | el portal cambió: contarlo, no improvisar selectores |
| 5 | `rate_limited` | esperar 30 s y reintentar una vez |

`retryable` dice si el reintento tiene sentido. `human_fix` dice qué hacer si hay
una persona delante. Los códigos de salida están explicados abajo.

### La sesión, el único paso humano

```bash
cyii auth grab --cdp http://127.0.0.1:9222   # si el agente conduce Chrome
pbpaste | cyii auth set                       # la persona, desde su navegador
```

Las dos validan la cookie contra la zona privada antes de guardarla. **Nunca
imprimas, pidas ni pegues una cookie en el chat**, ni su valor en un log o en un
commit. `cyii auth status --quiet` es el chequeo sano: 0 viva, 3 caducada; un
ping **no** la mantiene viva y tras caducar no se recupera sola.

Sin sesión, `consumption`, `audit`, `leaks` y `contract` siguen funcionando
sobre el archivo. Solo `sync`, `auth` y `debug` salen a internet.

### Leer los resultados

`ok: true` significa que el comando corrió, **no** que los datos estén completos.
`audit` con `complete: false` o `days_measured: 0` es una factura sin verificar;
`leaks` con `data: []` es comprobado y limpio, y con `insufficient: true` es "no
se pudo juzgar"; `consumption` con `complete: false` da un total mínimo. Los JSON
de `audit` y `leaks` llevan el número de contrato: resume con el alias
(`cyii contract alias casa`), no reproduzcas la salida cruda.

### Reglas duras

- Solo lectura: no paga, no tramita, no comunica lecturas, no cambia contratos.
- 1 petición por segundo y 20 por minuto, ya aplicado en el cliente. No lo
  esquives con paralelismo.
- Todo enlace que sale del HTML del portal se valida same-origin antes de mandar
  la cookie. Un enlace externo hace que `sync` salga con 4: se reporta, no se
  arregla a mano.
- No desactives la verificación TLS; el intermedio que el portal no envía viaja
  dentro del paquete.

[`AGENTS.md`](AGENTS.md) guarda las reglas de desarrollo y [`SKILL.md`](SKILL.md)
el cuándo usarlo.

## Códigos de salida

Pensados para scripts:

| Código | Significado |
|---|---|
| `0` | Todo bien. |
| `1` | Error genérico (disco, base de datos, red inesperada). |
| `2` | Uso incorrecto de la CLI. |
| `3` | Sesión caducada o cookie inválida: captura una nueva. |
| `4` | El portal devolvió un HTML o un formato que no se entiende. |
| `5` | Bloqueado o limitado por el portal: espera y reintenta. |

## Privacidad

- El CLI habla **solo** con `oficinavirtual.canaldeisabelsegunda.es`. No hay
  telemetría, ni analítica, ni servicios de terceros.
- Todo enlace que sale del HTML del portal se valida antes de usarlo: solo se
  sigue si es `https` en el dominio del portal. Un enlace externo aborta con
  código 4 en vez de mandarle la cookie de la sesión.
- **No se guarda tu contraseña**: no se pide en ningún momento.
- La cookie vive en tu disco con permisos `0600`; el histórico y los PDF, en
  `~/cyii-data/`. Nada sale de tu máquina.
- El ritmo está limitado a 1 petición por segundo y 20 por minuto, para no
  molestar al portal.

El modelo de seguridad completo y cómo avisar de un fallo están en
[`SECURITY.md`](SECURITY.md).

## Programación diaria (opcional, macOS)

`launchd/local.cyii.sync.plist` es una plantilla: launchd no expande `~`, así
que las rutas van absolutas y con dos marcadores que se sustituyen al instalar.

```bash
BIN="$(command -v cyii)"
sed -e "s|__CYII_BIN__|$BIN|g" -e "s|__CYII_HOME__|$HOME|g" \
  launchd/local.cyii.sync.plist > ~/Library/LaunchAgents/local.cyii.sync.plist

launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.cyii.sync.plist
launchctl kickstart -k gui/$(id -u)/local.cyii.sync   # prueba inmediata
```

Corre a las 9:17 y deja la salida en `~/cyii-data/sync.log` y los errores en
`~/cyii-data/sync.err`. El job apunta al binario instalado (`command -v cyii`)
porque macOS no deja que launchd lea dentro de `~/Documents`, `~/Desktop` ni
`~/Downloads`: si lo apuntas al checkout, falla con "Operation not permitted".

Con el tope medido de ~50 minutos, un job a hora fija solo funciona si la sesión
se inició esa misma mañana: a las 9:17 con una sesión de ayer, el `sync` sale con
código 3 sin archivar nada. Si quieres que se sincronice solo, lo que funciona es
un vigilante que compruebe si hay sesión y capture en ese momento, no un reloj
que dispare a ciegas. El repo **no instala** el LaunchAgent: copiarlo y darlo de
alta es el paso de arriba.

### Mantener la sesión viva: no funciona

Durante un tiempo este README dijo que la cookie caducaba por **inactividad** a
los ~70 minutos y que un ping cada 10 la reseteaba. Medido el 2026-12-10 con el
navegador real cargando la zona privada cada 10 minutos, no es así: sesión viva
a las 09:40, 09:50, 10:00, 10:10 y 10:20, y muerta a las 10:30. Cinco pings
correctos dentro y la sesión se cerró igual, así que hay un tope del portal y el
toque no cuenta como actividad.

`launchd/local.cyii.keepalive.plist` sigue en el repo por si alguien quiere
medirlo en su entorno, pero con estos datos no lo recomendamos: son 144
peticiones al día al portal para alargar una sesión que se cierra de todas
formas. Lo que sí funciona es iniciar sesión y hacer `sync` en el mismo rato; un
login al día deja el archivo diario completo, porque el portal publica con horas
de retraso.

```bash
BIN="$(command -v cyii)"
sed -e "s|__CYII_BIN__|$BIN|g" -e "s|__CYII_HOME__|$HOME|g" \
  launchd/local.cyii.keepalive.plist > ~/Library/LaunchAgents/local.cyii.keepalive.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.cyii.keepalive.plist
```

Para quitarlo:

```bash
launchctl bootout gui/$(id -u)/local.cyii.keepalive
rm ~/Library/LaunchAgents/local.cyii.keepalive.plist
```

launchd no corre con el Mac dormido: si lo dejas cerrado más de una hora, la
sesión caduca igual y toca capturar otra cookie. Los fallos quedan en
`~/cyii-data/keepalive.err`.

Tres límites que conviene tener claros:

- son 144 peticiones al día al portal para nada: el ritmo está muy por debajo
  del límite, pero no compran un minuto más de sesión;
- el binario que ejecuta launchd es una **foto** del instalado con `pipx`: si
  cambias el código, `pipx reinstall cyii-cli` para actualizarlo;
- si la sesión muere, el job **sigue ejecutándose y fallando con código 3** cada
  10 minutos: no puede recuperarla ni evita que caduque (ver la medición de
  arriba). Se arregla solo en cuanto capturas una cookie nueva, sin recargar el
  LaunchAgent; hasta entonces, esos pings son tráfico inútil al portal;
- esto es el techo, no un puente: el portal **no ofrece "Recordarme"**
  (comprobado: el login no tiene ni una casilla ni un parámetro de sesión
  persistente) y la cookie no se puede renovar sin navegador. Pasados esos ~50
  minutos, toca capturar otra.

## Desinstalar y borrar los datos

```bash
launchctl bootout gui/$(id -u)/local.cyii.sync   # si instalaste el LaunchAgent
rm ~/Library/LaunchAgents/local.cyii.sync.plist

pipx uninstall cyii-cli                          # o: rm -rf del checkout

rm -rf ~/cyii-data                               # base de datos y PDFs
rm ~/Library/Application\ Support/cyii/session.json
```

## Aviso legal

Proyecto **no oficial**, sin relación con el Canal de Isabel II ni con la
Comunidad de Madrid. Usa tu propia cuenta y tus propios datos, bajo tu
responsabilidad, y respeta las condiciones de uso de la Oficina Virtual. El CLI
solo lee y descarga; si el portal cambia, el proyecto puede dejar de funcionar
hasta que se adapte.

## Licencia

MIT. Ver [LICENSE](LICENSE).
