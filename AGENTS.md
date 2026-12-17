# AGENTS.md

`cyii` es una CLI de solo lectura que archiva el consumo de agua, las lecturas
del contador y las facturas en PDF del Canal de Isabel II en un SQLite local.
Este fichero es el contrato para un agente que la instala, la ejecuta o la
modifica. Para saber **cuándo** usarla está [`SKILL.md`](SKILL.md); para una
persona, el [`README`](README.md).

## Instalar y descubrir

```bash
pipx install "git+https://github.com/michelgoni/cyii-cli@v0.5.0"
cyii --version          # cyii 0.5.0
cyii instruct --json    # mapa completo, generado desde el parser
```

Cero dependencias en tiempo de ejecución, Python 3.9+. Desde un checkout,
`bin/cyii` funciona sin instalar nada.

Para que un agente la descubra sola, copia la skill a su directorio. En Hermes:

```bash
mkdir -p ~/.hermes/skills/cyii && cp SKILL.md ~/.hermes/skills/cyii/SKILL.md
```

En OpenCode y los clientes que leen `.agents/`, `.agents/skills/cyii/SKILL.md`
ya apunta a ese mismo fichero.

## El contrato

Con `--json`, stdout lleva **un único objeto** y la prosa va a stderr. El JSON es
estable; la tabla en texto no.

```json
{"ok": true,  "data": {...}}
{"ok": false, "error": {"type": "...", "message": "...", "retryable": false, "human_fix": null}}
```

| exit | `error.type` | Qué hace el agente |
|---|---|---|
| 0 | | listo |
| 1 | `internal` | parar y contar el fallo |
| 1 | `no_data` | ejecutar `cyii sync` |
| 1 | `cdp_unavailable` | arrancar Chrome con `--remote-debugging-port` o cambiar a `auth set` |
| 2 | `usage`, `ambiguous_contract` | corregir argumentos, o elegir con `--contract ID` |
| 3 | `session_expired` | **no reintentar**: pedir una cookie nueva |
| 4 | `unexpected_format` | el portal cambió: contarlo, no improvisar selectores |
| 5 | `rate_limited` | esperar 30 s y reintentar una vez |

`retryable` dice si el reintento tiene sentido. `human_fix` dice qué hacer si hay
una persona delante. `ok: true` significa que el comando corrió, **no** que los
datos estén completos: mira `complete`, `days_measured` e `insufficient`.

## La sesión, el único paso humano

```bash
cyii auth grab --cdp http://127.0.0.1:9222   # si el agente conduce Chrome
pbpaste | cyii auth set                       # la persona, desde su navegador
```

`auth grab` lee las cookies del dominio del portal por el protocolo de DevTools,
las filtra y las valida contra la zona privada. `auth set` las lee de stdin. Las
dos validan antes de escribir: si no abren, no guardan nada y salen con 3.

- **Nunca imprimas, pidas ni pegues una cookie en el chat**, ni su valor en un
  log o en un commit.
- `cyii auth status --quiet` es el chequeo sano: 0 viva, 3 caducada. Tras
  caducar no se recupera sola, y **un ping no la mantiene**: medido el
  2026-12-10, 45-50 minutos de vida con un toque cada 10 minutos dentro.
  Captura y usa en el mismo rato; un login al día deja el archivo completo
  porque el portal publica con horas de retraso.
- `consumption`, `audit`, `leaks`, `contract` y `export` no usan red. Solo
  `sync`, `auth` y `debug` salen a internet.

## Servidor MCP

`cyii mcp` sirve las consultas archivadas por stdio (JSON-RPC 2.0, solo
biblioteca estándar). Herramientas: `consumption`, `audit`, `leaks` y
`contracts`. Solo leen el SQLite local: no usan red ni sesión. Cada una devuelve
en `content[0].text` la misma envoltura que `--json` y marca `isError: true` al
fallar. stdout es el protocolo: no le pases `--json` ni esperes prosa. Las reglas
de `## El contrato` valen igual aquí.

El modelo de seguridad y cómo avisar de un fallo están en [`SECURITY.md`](SECURITY.md).

## Datos y rutas

- datos: `~/cyii-data/` (`cyii.db`, `invoices/*.pdf`), permisos 0600
- sesión: macOS `~/Library/Application Support/cyii/session.json`; Linux
  `~/.config/cyii/session.json`, 0600
- los JSON de `audit` y `leaks` llevan el número de contrato: resume con el
  alias (`cyii contract alias casa`), no reproduzcas la salida cruda

## Reglas duras

- Solo lectura: no paga, no tramita, no comunica lecturas, no cambia contratos.
- 1 petición por segundo y 20 por minuto, ya aplicado en el cliente. No lo
  esquives con peticiones en paralelo.
- Todo enlace que sale del HTML del portal se valida same-origin antes de mandar
  la cookie. Un enlace externo hace que `sync` salga con 4: se reporta, no se
  arregla a mano.
- No desactives la verificación TLS: el intermedio que el portal no envía viaja
  dentro del paquete (`cyii/certs/sectigo_ov_r36.pem`).
- Nunca imprimas ni commitees `session.json`, valores de cookies, números de
  contrato, direcciones ni datos personales. Las capturas reales van a
  `fixtures-local/`; en `fixtures/` solo hay datos inventados.
- Ante un fallo de parseo, sale con 4 y nombra el selector que falta; nunca
  devuelvas datos vacíos como éxito.

## El portal: lo que no se puede suponer

- El login es manual: reCAPTCHA Enterprise en un portlet Liferay. El CLI solo
  consume una cookie ya capturada (`auth grab` o `auth set`). No hay login
  automático, ni navegador headless, ni servicio de captchas.
- El CSV de consumo viene en **litros con punto decimal** y fechas `dd/mm/yyyy`;
  `Frecuencia` es `DIARIA` o `HORARIA`. Convierte a m3 solo en el borde del
  parseo: el esquema guarda m3.
- Las consultas horarias están limitadas a ventanas de 30 días y la retención es
  de ~183 días. Las facturas llegan en una sola página HTML y las URLs de los
  PDF se extraen del HTML, no se construyen.
- Ante 403/429 o un reset: espera 30 s, reintenta una vez y sale con 5.

## Desarrollo

```bash
.venv/bin/python -m pytest -q                          # suite offline
.venv/bin/python -m pytest tests/test_consumption.py -q # un fichero
.venv/bin/python -m pytest -q -m live                  # red y sesión real
python3 scripts/smoke.py                               # estados de usuario real
bin/cyii --help
```

- Python 3.9+, cero dependencias: `urllib`, `sqlite3`, `csv`, `html.parser`,
  `argparse`. Nada de `match` ni uniones PEP 604 en tiempo de ejecución; todos
  los módulos usan `from __future__ import annotations`.
- Tests offline por defecto (`pytest.ini`); lo que use red o sesión real va con
  `@pytest.mark.live`. Los unitarios no requieren sesión: usa fixtures y
  transportes falsos.
- Los códigos de salida son interfaz: si cambias uno, cambia README, SKILL.md y
  este fichero en el mismo commit.
- Commits convencionales en inglés, uno por tema. `main` se toca por pull
  request con la CI en verde; la fusión la decide Michel.

## Flujo de trabajo

[`PLAN.md`](PLAN.md) es la fuente de verdad del orden de tareas y su estado; lee
su sección "Estado de ejecución" y `git log` antes de empezar. Este fichero no
guarda instantáneas de estado.

- Una tarea por turno, disparada por la palabra literal `siguiente`.
- Cada tarea termina en un commit convencional, después de que pase la suite.
- Cada informe acaba con veredicto explícito: **terminada** o **no terminada**, y
  si no lo está, qué falta y si está bloqueada, aplazada o simplemente pendiente.
- Nunca `git push`, ni crear un remoto, ni instalar globalmente, ni tocar otros
  repos, salvo que Michel lo pida en ese turno.
