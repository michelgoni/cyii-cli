# cyii: CLI del Canal de Isabel II

**Objetivo:** archivar el consumo de agua (diario y horario), la lectura del contador y las facturas PDF de la Oficina Virtual del Canal de Isabel II, en local, y responder preguntas sobre ese histórico.

**Producto:** esto no es un script privado. Es una herramienta que **cualquier cliente del Canal** pueda instalar y usar con su propia cuenta, igual que la gente instala el CLI de Naturgy. Michel es el primero que la usa, pero el diseño, el README y los tests se escriben pensando en un desconocido que llega de GitHub sin contexto.

**Segundo camino de uso (Fase 3):** además de una persona en la terminal, el CLI se opera desde un agente con shell —OpenCode, Claude, Hermes— que lee `--json`. El CLI sigue siendo la base y el agente **no necesita MCP** para usarlo. Lo que falta no es capacidad, es **contrato** (envoltura JSON y errores tipados) y **descubrimiento** (`cyii instruct --json` y un `SKILL.md`).

**Dónde corre:** en el Mac de Michel, no en el VPS. Todo el proyecto, los datos y la programación viven en macOS. El VPS no interviene en nada.

**Arquitectura:** CLI de Python **solo stdlib** (`urllib`, `ssl`, `http.cookiejar`, `sqlite3`, `csv`, `html.parser`, `argparse`), compatible con **Python 3.9+** (`from __future__ import annotations` en todos los módulos, nada de `match` ni de tipos unión en runtime). Cero dependencias de ejecución: si mañana desaparece el venv, el CLI sigue funcionando. `pytest` es la única dependencia de desarrollo y vive en un `.venv` local. Fuente de verdad: SQLite en `~/cyii-data/cyii.db` + PDFs en `~/cyii-data/invoices/`. La autenticación **no** la hace el CLI: lee una cookie de sesión ya capturada del Chrome del Mac.

**Por qué no hay login automático:** el portal es Liferay con un portlet de login propio (`com_vass_cyii_ovir_login_module`) protegido por **reCAPTCHA Enterprise invisible**. La app móvil "Canal Clientes" (`es.canalgestion.cyapi`) es un envoltorio TWA del mismo portal, no tiene API propia. Por tanto: login con navegador real, cookie capturada aparte, y el CLI solo consume esa sesión. Prohibido 2Captcha y prohibido headless.

**Consecuencia para el usuario desconocido:** el CLI de Naturgy tiene dos puertas, contraseña y `auth import` desde el navegador. Aquí solo hay la segunda, así que el flujo de la cookie es la primera impresión del producto y no puede ser torpe. El README lo explica en cuatro pasos con las DevTools, `cyii auth status` dice si sigue viva, y el error de sesión caducada dice exactamente qué hacer. Quien no entienda ese paso no usará la herramienta, por buena que sea la parte de datos.

**Límites que el producto asume:** solo lectura, sin pagos ni trámites, sin guardar la contraseña nunca (no la pide), y sin ningún dato personal en el repo. Licencia MIT. El código funciona en macOS y Linux; Windows no se promete porque no se va a probar.

---

## Protocolo de ejecución (leer antes que nada)

Este plan se ejecutó en trece vueltas (Tareas 0 a 12), una por tarea; la Tarea 13 y las Tareas 14 a 16 son fases posteriores y siguen el mismo protocolo. El usuario **no** va a escribir instrucciones adicionales: solo la palabra `siguiente`. Todo lo que necesitas saber está aquí. Si algo no está aquí ni en `fixtures/`, se pregunta; no se improvisa.

1. **Una tarea por turno.** El primer mensaje del usuario será `empieza` y significa ejecutar la Tarea 0. Después, ejecuta la tarea, verifica, commitea, informa y **para**. No empieces la siguiente aunque el usuario diga "hazlo todo", "sigue" o "no pares". La única señal válida para continuar es `siguiente`.
2. **Orden estricto.** De la Tarea 0 a la 12, sin adelantos. Si una tarea depende de otra que no está hecha, no la empieces.
3. **Informe de cierre de cada tarea**, cinco líneas máximo:
   - número y nombre de la tarea;
   - hash del commit;
   - resumen de `.venv/bin/python -m pytest -q` (`N passed`);
   - decisiones que tomaste por tu cuenta y por qué;
   - qué queda pendiente o qué te bloqueó, si algo.
4. **Bloqueo = parar.** Si falta la sesión, falta un dato marcado como "no verificado" o un selector no aparece: paras y dices exactamente qué necesitas y qué has intentado. No inventes endpoints, parámetros ni selectores, no rellenes con datos de ejemplo y no marques la tarea como hecha.
5. **Nunca imprimas** el contenido de `session.json`, la cabecera `Cookie`, ni datos personales en logs, tests, informes o mensajes de error. Enmascara siempre.
6. **Reanudar una sesión cortada:** `git log --oneline`, compara con la lista de commits de este plan y continúa por la primera tarea cuyo commit **no** exista. No repitas tareas ya commiteadas.
7. **Alcance:** solo trabajas dentro de `~/Documents/repos/CIIICLI`. No publicas en GitHub, no haces `git push`, no creas repos remotos, no tocas otros repos, no instalas nada global (ni Homebrew, ni `sudo`), no cambias la config de OpenCode. Publicar es decisión de Michel, no del agente: tú dejas el repo listo, él decide.
8. **Antes de cada commit:** tests en verde. Si un test no puede pasar sin red ni sesión, márcalo `@pytest.mark.live` y que no corra por defecto; el resto tiene que pasar en local.

---

## Contexto técnico verificado (28-nov-2026)

Datos comprobados a mano antes de escribir este plan. No son suposiciones.

| Hecho | Detalle |
|---|---|
| Entorno | macOS, Chrome. `python3` del sistema vía Xcode Command Line Tools. `curl` y `openssl` (LibreSSL) ya presentes, no hay que instalar nada |
| Portal | `https://oficinavirtual.canaldeisabelsegunda.es` (Liferay 7, servidor `pweblf02`) |
| Login | POST a `/inicio?p_p_id=com_vass_cyii_ovir_login_module&...&p_auth=<token>`, campo `g-recaptcha-response` |
| reCAPTCHA | Enterprise invisible, sitekey `6LepBbkpAAAAAO5KsoPikZJ1BQEevMuYz6Z7x8_R` |
| Consumo | `/group/ovir/consumo` (redirige a login si no hay sesión) |
| Cambio de contrato | POST al portlet de contratos con el radio `_ovirwflistadocontratosmodule_INSTANCE_<id>_contractOption` (verificado en la Tarea 2; `contratoPorDefecto` no existe) |
| Facturas | `/group/ovir/facturas-y-consumo`: tabla completa en el HTML (sin paginación de servidor). Cada fila trae una URL de recurso Liferay con parámetros cifrados (`_facturaId`, `_formato`, `shuo=1`): hay que extraer el `href`, no se puede construir |
| Límite de consulta | ventana máxima de 30 días por consulta horaria |
| Retención | consumo ~183 días; facturas 5 años |
| **TLS roto** | el servidor **no envía el intermedio**; sin él, curl y Python fallan con `CERTIFICATE_VERIFY_FAILED`. Hay que descargarlo y empaquetarlo (comando en la Tarea 0). Sin ese fichero no hay conexión. |
| Cortes intermitentes | ~1 de cada 3 conexiones nuevas se resetea. Reintentar una vez con backoff de 2 s lo resuelve. No es bloqueo por fingerprint. |

**Cookies:** la sesión viaja en `JSESSIONID`, y esa cookie es `HttpOnly`, así que `document.cookie` no la ve. Se copia de las DevTools del Chrome, que es donde ya está el usuario logueado. Puede haber cookies adicionales de balanceo: guardar **todas** las del dominio.

**Verificado el 29-nov-2026 en la Tarea 2** (detalle real en `fixtures-local/CAPTURE.md`; forma pública en `fixtures/CAPTURE.md`):
- el parámetro de contrato es el campo `_contractOption` del formulario del portlet, más el select `_contratosFiltro`; no existe `contratoPorDefecto`;
- el CSV de consumo es un recurso de portlet (`p_p_resource_id=%2Ftelelecturas%2Fexport-csv`) que usa el filtro fijado por un POST previo a `buscaForm`; viene en **litros con punto decimal**, `dd/mm/yyyy` y cabecera de 7 columnas;
- el listado de facturas no tiene paginación de servidor: las 30 facturas (≈5 años) llegan en el HTML y "Ver más" solo desoculta filas ya presentes;
- las lecturas estimadas se marcan en la columna `CÁLCULO`: `ESTIMACIÓN` frente a `DIFERENCIA DE ÍNDICES`.

**Aún sin verificar:** vida real de la sesión inactiva (se mide entre la Tarea 11 y la 12, con una noche por medio).

---

## Primer contacto con gentle-ai (15 minutos, antes de la Tarea 0)

Gentle-ai no es un modelo: es una capa encima de OpenCode que instala agentes, permisos y skills. Lo que te cambia el día a día es que el agente por defecto, `gentle-orchestrator`, casi no escribe código: reparte el trabajo en subagentes y revisa lo que vuelve.

**Modelo mental, en cinco líneas**

- Tú decides qué tarea se hace y cuándo se pasa a la siguiente.
- `gentle-orchestrator` lee, descompone y delega. No es el que teclea.
- `gentle-ai-explore` mapea el repo sin editar. `gentle-ai-worker` implementa. `gentle-ai-verify` comprueba.
- Los `review-*` revisan el resultado desde ángulos distintos (riesgo, legibilidad, fiabilidad) y `jd-judge-a` / `jd-judge-b` son los dos jueces finales.
- Los subagentes son `hidden`: no salen en el selector, se invocan pidiéndoselos al principal.

**Comprobar que lo tienes, en el Mac, antes de nada**

```bash
opencode --version
gentle-ai --version                    # si no existe, no está instalado en el Mac
opencode debug agents --standalone     # deben salir los 14 gentle-* más los builtin
```

Si `gentle-ai` no está, el plan funciona igual con el agente por defecto, pero entonces no estás aprendiendo gentle-ai. Y ojo: `gentle-ai doctor` dice ser de solo lectura y se autoactualiza si ve versión vieja. No lo lances esperando cero efectos.

**Comprobado en el Mac (28-nov-2026):** `opencode 2.4.2` + `gentle-ai 2.5.0`, con los 12 subagentes presentes y el smoke test del orchestrator devolviendo `OK`. Funciona, pero **2.5.0 está muy por detrás**: la última publicada es **v5.1.0** (27-nov-2026), y precisamente esa versión arregla las revisiones asíncronas en OpenCode 2.4.2. Este plan se apoya en los agentes de revisión y en el Judgment Day, así que **se actualiza antes de la Tarea 0**, no a mitad: ahora no hay código que romper.

Orden correcto, antes de la Tarea 0:

```bash
cp -R ~/.config/opencode ~/.config/opencode.bak-$(date +%F)
brew upgrade gentle-ai        # o el binario darwin_* del release si no vino de brew
gentle-ai sync                # actualiza plugins y guidance gestionados
gentle-ai --version           # debe dar 5.x
```

Si tras el `sync` los agentes no cambian, se repite el `install` con los mismos componentes que ya tenías. Después de actualizar, repetir las tres comprobaciones de arriba antes de tocar el repo.

Para listar agentes sin que el grep te devuelva los prompts enteros:

```bash
opencode debug agents --standalone | jq -r '.[] | select(.id|test("gentle|review|jd-")) | "\(.mode)\t\(.id)"'
```

**Calentamiento con un repo de juguete (10 minutos, no en el repo de cyii)**

```bash
mkdir -p ~/Documents/repos/gentle-warmup && cd ~/Documents/repos/gentle-warmup && git init
echo "# warmup" > README.md && git add -A && git commit -m "chore: init"
opencode
```

Pídele: "Crea `fizzbuzz.py` con `fizzbuzz(n)` y `test_fizzbuzz.py` con pytest. Antes de escribir nada, dime qué ficheros vas a crear y en qué orden. Luego impleméntalo, pasa los tests y haz un commit."

Mientras lo hace, fíjate en tres cosas: cuántos subagentes arranca, si respeta el orden que te anunció, y qué revisa antes de commitear. Después pregunta "¿qué subagente hizo cada parte?" y comprueba con `git log`. Eso te da el modelo mental en un rato y sin ensuciar el proyecto bueno.

**Cuatro hábitos que marcan la diferencia**

1. Pídele el plan antes del código y corrígelo ahí. Es más barato que corregir el diff.
2. Una tarea por vuelta, como dice el protocolo. Si le dejas las trece de golpe, no aprendes nada y no revisas nada.
3. Cuando algo te chirríe, no lo arregles tú: pídelo explícito. "Usa `gentle-ai-verify` para revisar la Tarea 4" o "usa `review-risk` sobre `auth.py`". Ahí es donde se ve para qué sirve cada agente.
4. El commit es el botón de deshacer. Nada se da por bueno sin que hayas mirado el diff.

**Lo que no esperes:** que te enseñe paso a paso mientras escribe. Trabaja solo por diseño, no en modo tutorial. El aprendizaje sale de leer sus diffs y de pedirle que justifique decisiones, no de mirarlo teclear.

---

## Runbook de la sesión (para Michel)

Esto no lo ejecuta el agente, lo haces tú.

```bash
cd ~/Documents/repos/CIIICLI   # el plan ya está aquí, no hay que copiar nada
opencode              # ábrelo desde esta carpeta, no desde ~
```

En el Mac, `engram init CIIICLI` solo si tienes Engram instalado aquí; si no, ese paso sobra. Igual con `opencode-subagents`: es del setup del VPS, en el Mac ignóralo si no existe.

Después solo hay dos palabras:

1. `empieza` para la Tarea 0.
2. `siguiente` para cada tarea siguiente, después de mirar el diff (`git show --stat`).

Ahí acaba tu trabajo. Si el agente pide algo, es porque está bloqueado de verdad: la sesión, un dato del portal o una decisión de producto que no está en el plan.

Para ver lo que hace por debajo, si tu OpenCode tiene gentle-ai: `<leader>down` entra al primer subagente, `<leader>a` cambia de agente, flechas izquierda/derecha ciclan. Si no lo tiene, no pasa nada: el plan funciona igual con el agente por defecto.

Cuando el agente te pida la sesión del portal (Tarea 2), es cosa de treinta segundos y está explicado en la propia tarea.

---

## Reglas duras

1. **Solo lectura.** GET/POST de consulta y descarga. Nunca pagos, nunca alta/baja de servicios, nunca comunicación de lectura, nunca cambio de datos de contrato.
2. **Nada de credenciales en el repo.** Ni contraseñas, ni cookies, ni tokens, ni el número de contrato real, ni dirección, ni nombre. `fixtures/` va siempre anonimizado.
3. **Ritmo:** máximo 1 petición por segundo y 20 por minuto. Ante 403/429 o reset: parar, esperar 30 s, un reintento, y si falla salir con código 5.
4. **Nada de dependencias nuevas de ejecución.** Si algo parece necesitar `requests`, `bs4` o `pandas`, no lo necesitas: usa stdlib. La única excepción es `pytest`, dentro de `.venv` y solo para tests. Nada global, nada de `sudo`, nada de Homebrew.
5. **Esquema de datos:** cada cambio va con migración idempotente (`CREATE TABLE IF NOT EXISTS` + `PRAGMA user_version`).
6. **Si un parseo cambia de forma**, el CLI falla con código 4 y un mensaje que diga qué selector no encontró. Nunca devolver datos vacíos como si fueran buenos.
7. **Rutas de macOS con espacios:** siempre entrecomilladas en shell, y en Python `pathlib.Path.home()` en vez de concatenar strings.

**Códigos de salida:** `0` ok · `1` error genérico · `2` uso incorrecto · `3` sesión caducada · `4` HTML/formato inesperado · `5` bloqueado o rate-limited.

---

## Estructura del repo

```
CIIICLI/
  PLAN.md
  README.md
  LICENSE                     # MIT
  pyproject.toml              # instalable con pipx, cero dependencias
  pytest.ini
  .gitignore
  .github/workflows/tests.yml # CI: ubuntu 3.9/3.12 + macos 3.12
  cyii/certs/sectigo_ov_r36.pem
  launchd/local.cyii.sync.plist
  bin/cyii                    # entrypoint: python3 -m cyii "$@"
  cyii/
    __init__.py
    cli.py                    # argparse, subcomandos, códigos de salida
    config.py                 # rutas de macOS, permisos 0600
    http.py                   # SSLContext con intermedio, cookie jar, retry
    auth.py                   # carga/valida sesión, `auth status`
    portal.py                 # endpoints, p_auth, selección de contrato
    consumption.py            # descarga y parseo del CSV
    invoices.py               # listado y descarga de PDFs
    store.py                  # SQLite, esquema, upsert idempotente
    reports.py                # audit y leaks
  fixtures/                   # SINTÉTICOS, van al repo público
    CAPTURE.md
    consumo_diario.csv
    consumo_horario.csv
    consumo_page.html
    facturas_page.html
  fixtures-local/             # capturas reales de Michel, gitignored
  tests/
    test_consumption.py
    test_store.py
    test_reports.py
    test_http.py
    conftest.py
```

Rutas en el Mac:

- repo: `~/Documents/repos/CIIICLI` (el directorio se llama CIIICLI; el paquete Python y el comando siguen siendo `cyii`)
- sesión: `~/Library/Application Support/cyii/session.json` (0600, directorio 0700)
- datos: `~/cyii-data/` (`cyii.db`, `invoices/`, `sync.log`)

---

## Tareas y commits

Cada tarea termina en **un commit**. Mensajes en Conventional Commits, en inglés.

### Tarea 0 — Repo, esqueleto y TLS

**Commit:** `chore: scaffold project with bundled sectigo intermediate`

- Comprobar el intérprete antes de nada: `python3 -V`. Tiene que dar 3.9 o superior. Si el comando no existe, paras y dices que hace falta `xcode-select --install`.
- `git init` si el directorio aún no es repo, y que el primer commit incluya el `PLAN.md` tal cual junto con lo que crees aquí.
- Crear el venv de desarrollo, que es lo único que necesita instalación:

  ```bash
  python3 -m venv .venv
  .venv/bin/python -m pip install -q -U pip pytest
  .venv/bin/python -m pytest --version
  ```

  Todos los comandos de test del resto del plan se ejecutan así: `.venv/bin/python -m pytest -q`.
- Crear el árbol de arriba con módulos vacíos y `bin/cyii` ejecutable (`chmod +x`, shebang `#!/usr/bin/env python3`). Incluye desde ya `LICENSE` (texto MIT, año 2026, titular Michel) y `pyproject.toml`:

  ```toml
  [project]
  name = "cyii-cli"
  version = "0.1.0"
  description = "Archiva consumo y facturas de la Oficina Virtual del Canal de Isabel II"
  requires-python = ">=3.9"
  dependencies = []

  [project.scripts]
  cyii = "cyii.cli:main"

  [build-system]
  requires = ["setuptools>=61"]
  build-backend = "setuptools.build_meta"
  ```

  Cero dependencias es un requisito del producto, no un detalle: `pipx install git+https://github.com/...` tiene que funcionar sin compilar nada.
- Descargar el intermedio TLS y dejarlo en el repo. El servidor no lo envía, así que sin este fichero cualquier cliente falla:

  ```bash
  mkdir -p certs
  curl -sS -o /tmp/cyii-inter.crt http://crt.sectigo.com/SectigoPublicServerAuthenticationCAOVR36.crt
  openssl x509 -inform DER -in /tmp/cyii-inter.crt -out certs/sectigo_ov_r36.pem
  ```

  Debe salir `subject=C = GB, O = Sectigo Limited, CN = Sectigo Public Server Authentication CA OV R36` e `issuer=... CN = Sectigo Public Server Authentication Root R46`. Si el emisor no coincide, el certificado del portal ha cambiado: saca la URI `CA Issuers` del certificado servido (`openssl s_client -connect oficinavirtual.canaldeisabelsegunda.es:443 -showcerts </dev/null 2>/dev/null | openssl x509 -noout -text | grep -A1 "Authority Information Access"`) y descarga esa. En macOS `openssl` es LibreSSL y estos comandos funcionan igual.
- `.gitignore`: `*.db`, `*.pdf`, `session.json`, `.venv/`, `__pycache__/`, `.engram/`, `*.log`, `fixtures-local/`.
- `cyii/http.py`: `build_ssl_context() -> ssl.SSLContext`:

  ```python
  ctx = ssl.create_default_context()           # raíces del sistema (macOS: /etc/ssl/cert.pem)
  ctx.load_verify_locations(str(CERT_PATH))    # intermedio de Sectigo
  ```

  Si `create_default_context()` no encuentra raíces, se cae a `cafile="/etc/ssl/cert.pem"` y se documenta en el README. No se usa `verify_mode = CERT_NONE` bajo ninguna circunstancia.
- `cyii/http.py`: `fetch(url, *, cookies=None, method="GET", data=None, headers=None) -> Response` con urllib, timeout 30 s y un reintento con backoff de 2 s si salta `ConnectionResetError` o `ssl.SSLError`.
- Test `tests/test_http.py::test_ssl_context_loads_intermediate` (sin red) y `test_fetch_homepage_live` con `@pytest.mark.live`.
- `pytest.ini` con `markers = live: requiere red y sesión del portal` y `addopts = -m "not live"`, para que los tests con red no corran por defecto ni suelten warnings.

**Hecho cuando:** `.venv/bin/python -m pytest -q` pasa y el test live devuelve HTTP 200 de la portada **sin** `-k` ni desactivar la verificación.

### Tarea 1 — Sesión

**Commit:** `feat(auth): load and validate session cookie file`

- Fichero de sesión en `~/Library/Application Support/cyii/session.json`, permisos **0600**, formato:

  ```json
  {
    "captured_at": "2026-11-28T19:05:00+01:00",
    "user_agent": "Mozilla/5.0 ... Chrome/131 ...",
    "cookies": {"JSESSIONID": "...", "LB_COOKIE": "..."}
  }
  ```

- `cyii auth status`: GET `/group/ovir/consumo` sin seguir redirects. 200 → sesión válida (exit 0). 302 a `/c/portal/login` → exit 3 con "sesión caducada, captura una cookie nueva".
- `cyii auth set` lee de **stdin** y acepta dos formatos: el JSON de arriba, o una cabecera cruda `JSESSIONID=...; otra=...`. El segundo formato existe para que funcione `pbpaste | bin/cyii auth set` en el Mac. Nunca por argumento, para no dejarlo en el historial de shell.
- Valida contra el portal **antes** de guardar: si la cookie no abre `/group/ovir/consumo`, no se escribe nada y sale 3.
- `user_agent`: si no viene en el JSON, se usa la constante `DEFAULT_UA` de `config.py` con una UA de Chrome de macOS. Se envía siempre, porque un UA de Python dispara protección.
- `config.py` usa `pathlib.Path.home()`, crea el directorio con `0o700` y comprueba que el fichero es `0o600`; si no, se niega a usarlo.

**Hecho cuando:** `cyii auth status` sale 0 con sesión buena y 3 con una cookie inventada.

**Cómo se captura la cookie en el Mac** (esto lo hace Michel, el agente no puede):

1. Chrome, sesión iniciada en `oficinavirtual.canaldeisabelsegunda.es`.
2. Opción corta: DevTools (`⌥⌘I`) → pestaña Network → recarga → clic en cualquier petición al dominio → Request Headers → copiar el valor entero de `Cookie`.
3. En la terminal: `pbpaste | bin/cyii auth set`.
4. Opción larga si la corta falla: DevTools → Application → Cookies → `https://oficinavirtual.canaldeisabelsegunda.es` → copiar a mano `JSESSIONID` y las demás del dominio en el JSON.

### Tarea 2 — Captura de fixtures (bloqueante, requiere sesión real)

**Commit:** `test: add synthetic fixtures from real portal shapes`

- `cyii debug dump --page consumo|facturas --out fixtures-local/` que guarda el HTML recibido y, si es descarga directa, el CSV. **Las capturas reales van a `fixtures-local/`, que está en `.gitignore` y nunca se publica.**
- `fixtures-local/CAPTURE.md` con la captura real, los cinco puntos sin verificar y sus valores reales.
- Construir `fixtures/` **sintéticos** a partir de esas capturas: misma estructura, mismos separadores, mismas etiquetas y selectores, mismos formatos de fecha, pero valores inventados y fechas desplazadas. Es lo único que va al repo público: una captura real anonimizada sigue teniendo tu patrón de consumo, tus fechas y tu número de contador.
- Anonimizar de verdad en el sintético: contrato, dirección, titular, DNI, importes, y cualquier identificador interno del portal (ids de factura, tokens de portlet). Si un id es necesario para que parsee, inventa uno con el mismo formato.

**Hecho cuando:** `fixtures/` tiene los cuatro ficheros sintéticos, `fixtures-local/` está ignorado por git (`git check-ignore -v fixtures-local/` lo confirma) y `CAPTURE.md` responde a los cinco puntos.

**Si no hay sesión válida, esta tarea no se puede hacer.** En ese caso para y reporta exactamente: "necesito sesión del portal, `cyii auth status` devuelve 3, pídeme que capture la cookie". No intentes loguearte tú, ni abras un navegador, ni pidas la contraseña.

### Tarea 3 — Contratos y p_auth

**Commit:** `feat(portal): resolve contracts and csrf token`

- `portal.py`: `list_contracts()`, `select_contract(contract_id)`, `csrf_token(url) -> str` (extrae `p_auth` de la query o del HTML).
- Test con `fixtures/consumo_page.html`: extrae `p_auth` e id de contrato aunque el HTML venga cambiado de orden.

**Hecho cuando:** con fixture, `list_contracts()` devuelve ≥1 contrato y `csrf_token()` no está vacío.

### Tarea 4 — Consumo diario

**Commit:** `feat(consumption): parse daily consumption csv`

- `consumption.py`: `parse_csv(text) -> list[Reading]` con `Reading(date, m3)`.
- El portal entrega **litros con punto decimal** (verificado en la Tarea 2), no m³.
- Manejar punto y coma decimal (por si el formato cambia), BOM, líneas de cabecera basura y fechas `dd/mm/yyyy`; convertir litros a m³ en esta frontera, que es lo que guarda el esquema.
- Test con `fixtures/consumo_diario.csv`: número de filas, primer y último día, suma total.

### Tarea 5 — Consumo horario en ventanas de 30 días

**Commit:** `feat(consumption): fetch hourly windows with 30-day cap`

- `fetch_hourly(start, end)` parte el rango en ventanas de ≤30 días, concatena y deduplica por timestamp.
- Rechaza rangos >183 días con mensaje claro (retención del portal).
- Test sin red con transporte falso; live opcional.

### Tarea 6 — Almacén

**Commit:** `feat(store): sqlite schema with idempotent upsert`

```sql
CREATE TABLE IF NOT EXISTS contracts (id TEXT PRIMARY KEY, alias TEXT, meter_diameter_mm INTEGER);
CREATE TABLE IF NOT EXISTS readings (
  contract_id TEXT NOT NULL, ts TEXT NOT NULL, m3 REAL NOT NULL,
  granularity TEXT NOT NULL CHECK (granularity IN ('hour','day')),
  source TEXT NOT NULL DEFAULT 'portal',
  PRIMARY KEY (contract_id, ts, granularity)
);
CREATE TABLE IF NOT EXISTS invoices (
  id TEXT PRIMARY KEY, contract_id TEXT, period_start TEXT, period_end TEXT,
  issued_on TEXT, amount_eur REAL, m3 REAL, estimated_read INTEGER,
  pdf_path TEXT, downloaded_at TEXT
);
```

- `upsert_readings()` ignora duplicados y **no** sobrescribe un valor existente salvo `--force`.
- `gaps()` devuelve días sin dato en un rango.

**Hecho cuando:** importar dos veces el mismo CSV deja el mismo número de filas.

### Tarea 7 — Facturas

**Commit:** `feat(invoices): list and download invoice pdfs`

- `invoices.py`: `list_invoices()`, `download_pdf(invoice_id, dest)`, nombre `YYYY-MM-DD_<id>.pdf`.
- No re-descargar si ya existe con el mismo tamaño.
- Test con `fixtures/facturas_page.html`.

### Tarea 8 — `cyii sync`

**Commit:** `feat(cli): add sync command`

- `cyii sync`: contratos → huecos de consumo (diario y horario de los últimos N días, por defecto 2) → facturas nuevas → resumen.
- `--json` para salida máquina; legible por defecto: `3 contratos, 48 lecturas nuevas, 1 factura nueva, 0 huecos`.
- `--quiet` silencioso si no hay novedades.

### Tarea 9 — Auditoría de factura

**Commit:** `feat(reports): audit invoices against metered consumption`

- Por factura: suma el consumo del periodo, compáralo con los m³ facturados, marca desviación >5% y señala si la lectura fue estimada.
- Bloques de la tarifa 2026 en `cyii/tariff_2026.json`. Si el documento oficial no está accesible, la tarea se limita a m³ y deja el coste fuera; dilo en el informe.
- Salida: `periodo, m³ facturados, m³ medidos, desviación, estimada sí/no`.

### Tarea 10 — Fugas

**Commit:** `feat(reports): detect continuous night consumption`

- `cyii leaks --days 14`: mínimo horario entre 02:00 y 05:00 por día. Consumo >0.005 m³ en **7 días consecutivos** = sospecha.
- Salida JSON: `{contract, days_flagged, night_avg_m3, first_day, last_day}`.

### Tarea 11 — Programación en macOS y README base

**Commit:** `docs: usage, launchd schedule and cookie refresh procedure`

- `launchd/local.cyii.sync.plist` con `Label` `local.cyii.sync`, `ProgramArguments` `[<ruta absoluta>/bin/cyii, sync, --quiet]`, `StartCalendarInterval` 9:17, y logs en `~/cyii-data/sync.log` y `sync.err`. Ruta absoluta real, no `~`: launchd no expande la tilde.
- Copia del plist en `~/Library/LaunchAgents/` y alta con:

  ```bash
  cp launchd/local.cyii.sync.plist ~/Library/LaunchAgents/
  launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.cyii.sync.plist
  launchctl kickstart -k gui/$(id -u)/local.cyii.sync   # prueba inmediata
  launchctl print gui/$(id -u)/local.cyii.sync | head -20
  ```

  **Solo si la Tarea 2 demuestra que la sesión sobrevive la noche.** Si no sobrevive, el plist se queda en el repo sin instalar, y el README explica que `sync` se lanza a mano tras el login.
- `README.md` con lo mínimo: qué hace, comandos, códigos de salida, cómo refrescar la cookie, cómo desinstalar el LaunchAgent (`launchctl bootout gui/$(id -u)/local.cyii.sync`). La versión pública y pulida se hace en la Tarea 12.
- Cierre: `.venv/bin/python -m pytest -q` completo y `git log --oneline` en el informe.

### Tarea 12 — Empaquetado, CI y README público

**Commit:** `chore: packaging, ci and public readme`

- Comprobar que el paquete se instala sin dependencias: `.venv/bin/python -m pip install -e .` y luego `.venv/bin/cyii --version` responde.
- `.github/workflows/tests.yml`: matriz `ubuntu-22.04 / 3.9` y `ubuntu-latest / 3.12` en cada push, más un job `macos-latest / 3.12` que solo corre con `workflow_dispatch`. Pasos `pip install pytest`, `python -m pytest -q`. Sin secretos, sin red: los tests `live` quedan fuera por `addopts`. El 2026-12-03 se retiró la leg de macOS 3.9 y macOS pasó a ejecutarse a mano: ver la nota de ejecución.
- `README.md` público, en español, pensado para quien llega de GitHub sin contexto:
  1. qué es y qué no es (solo lectura, no paga, no tramita);
  2. requisitos: Python 3.9+, macOS o Linux;
  3. instalación: `pipx install git+https://github.com/<usuario>/cyii-cli` o clonar y `bin/cyii`;
  4. primer uso con la cookie, en cuatro pasos con DevTools y `cyii auth status` al final;
  5. comandos con un ejemplo de salida real;
  6. códigos de salida, para que se pueda usar en scripts;
  7. privacidad: no se envía nada a ningún servidor salvo el propio Canal, no se guarda la contraseña, el histórico vive en tu disco;
  8. aviso legal: proyecto no oficial, sin relación con el Canal de Isabel II, uso bajo tu responsabilidad y respetando sus condiciones;
  9. cómo desinstalar y cómo borrar los datos.
- Auditoría final de datos personales antes de dar por cerrada la tarea:

  ```bash
  git grep -nE "JSESSIONID|contrato|titular|[0-9]{8,}" -- . ':!*.pem'
  ```

  Cualquier coincidencia se revisa y se elimina. Los certificados `.pem` se excluyen porque contienen números largos legítimos.
- Checklist de publicación **para Michel, no para el agente**: decidir si el repo es público, descripción y topics (`canal-de-isabel-ii`, `water`, `cli`, `spain`, `home-assistant`), confirmar que `LICENSE` se ve, y decidir si se anuncia. El agente **no** crea el repo remoto ni hace `git push`: termina con `git status` limpio y el `git log --oneline` en el informe.

### Tarea 13 — Documentación en el terminal (fase 2)

**Commit:** `feat(cli): document the CLI from the terminal`

Esta tarea no estaba en las trece vueltas originales: nace de usar el producto. Quien lo instala con `pipx` no tiene el README a mano, y la ayuda actual no explica qué se puede hacer.

- **Ayuda de verdad:** cada subcomando lleva `description=` propia (hoy `cyii sync --help` solo lista opciones y no dice qué hace) y el parser principal un `epilog` con tres ejemplos encadenados (`auth set` → `sync` → `audit`) y la tabla de códigos de salida, usando `RawDescriptionHelpFormatter` para que no se reflowe.
- **`cyii guide`:** texto corto en español con lo que no cabe en `--help`: qué hace y qué no hace, los cuatro pasos de la cookie, el flujo `sync` → `audit` → `leaks`, y dónde viven los datos y la sesión. Nada que el README no diga, pero disponible sin conexión.
- **Tests:** `cyii --help` menciona los seis comandos, al menos un ejemplo y los seis códigos de salida; `cyii sync --help` incluye su descripción; `cyii guide` menciona `auth set`, los seis comandos y los seis códigos, y no filtra secretos.
- **README:** una fila en la tabla de comandos para `cyii guide`.

**Hecho cuando:** `cyii --help`, `cyii <comando> --help` y `cyii guide` explican qué se puede hacer sin abrir GitHub, `.venv/bin/python -m pytest -q` en verde y un solo commit.

---

## Fase 3 — Camino agente (Tareas 14–16)

**Qué se persigue.** Un agente con shell —OpenCode, Claude, Hermes— opera el CLI leyendo JSON, sin MCP y sin capa intermedia. **Nada de esto añade capacidad**: hoy un agente con shell ya puede llamar a `bin/cyii`. Lo que falta es un **contrato** que el agente pueda razonar sin adivinar y una **puerta de descubrimiento** para que sepa que el CLI existe.

**Prior art (verificado 2026-11-30).** `ivorpad/mercadona-cli` (★337) y `Jotis86/naturgy_cli`, el que inspiró este proyecto, **no tienen MCP**: el agente entra por shell y lee `--json`. `berendgort/mercadona-cli` publica MCP como **extra del mismo paquete** (`mercadona-cli[mcp]`) y, sobre todo, `merca instruct --json` con la taxonomía `ok` / `error_type` / `retryable` / `human_fix`. `abracadabra50/open-supermarkets` (★144) ofrece CLI · HTTP · MCP · Skills sobre un mismo núcleo. Conclusión: el ecosistema converge en **núcleo CLI + contrato JSON + adaptador opcional**, y el contrato va primero.

**Lo que esta fase NO hace.** No implementa MCP (ver Fase 4), no cambia la autenticación y no elimina el paso humano de `sync`: la cookie sigue caducando y alguien tiene que capturarla en Chrome. El resto de comandos funcionan sobre el archivo, sin humano y sin red.

**Regla de la fase.** El contrato no se escribe a mano al lado del código: se genera desde `build_parser()`, para que `--help`, `instruct` y `SKILL.md` no puedan divergir de lo que el CLI realmente acepta. Es la misma razón por la que `USAGE_EPILOG` y `GUIDE_TEXT` viven en `cyii/cli.py` desde la Tarea 13.

### Tarea 14 — Contrato JSON uniforme

**Commit:** `feat(cli): add a uniform json contract for agents`

Hoy conviven tres dialectos: `sync --json`, `audit --json` y `leaks`, que emite JSON sin bandera. Un agente tiene que memorizar cuál habla cuál. Se unifican en uno solo.

- **Módulo nuevo `cyii/contract.py`:** `success(data)` y `failure(type, message, retryable, human_fix, **extra)`. Éxito `{"ok": true, "data": ...}`; fallo `{"ok": false, "error": {...}}`.
- **`--json` global:** se acepta antes o después del subcomando (`cyii --json audit` y `cyii audit --json`), con un parser padre compartido. Con `--json`, stdout lleva **exactamente un** objeto JSON y nada más, en éxito y en fallo; la prosa humana sigue por stderr. Los **códigos de salida no cambian** (0/1/2/3/4/5), porque ya son contrato.
- **Taxonomía** (el código manda; el tipo lo refina):

  | `type` | exit | `retryable` | `human_fix` |
  |---|---|---|---|
  | `internal` | 1 | no | — |
  | `no_data` | 1 | no | `Ejecuta cyii sync primero` |
  | `usage` | 2 | no | — |
  | `ambiguous_contract` | 2 | no | devuelve `candidates` |
  | `session_expired` | 3 | no | los cuatro pasos de la cookie |
  | `unexpected_format` | 4 | no | — |
  | `rate_limited` | 5 | sí | `Espera 30 s y reintenta` |

- **Cambio incompatible, y se asume:** la carga útil de `sync`, `audit` y `leaks` pasa dentro de `data`. Un solo dialecto vale más que dos para siempre; el proyecto está en `0.1.0` y el único consumidor real es el README. Sube a **`0.2.0`** y el README documenta envoltura y tabla.
- **`leaks`:** su salida es JSON por naturaleza, así que emite la envoltura siempre y `--json` es un no-op documentado. No se le inventa una tabla humana que nadie ha pedido.
- **Nunca** entran en la envoltura la cookie, el contenido de `session.json` ni datos personales; `debug dump` devuelve solo rutas y conteos.
- **Tests:** cada código de salida mapea a su tipo con su `retryable` y su `human_fix`; `--json` funciona en las dos posiciones; stdout tiene un solo objeto y nada más; `ok:false` implica exit distinto de cero; la envoltura de éxito aparece en todos los comandos; ningún secreto en la salida; los seis códigos siguen devolviéndose igual (regresión).

**Hecho cuando:** todos los comandos emiten la envoltura con `--json`, los seis códigos conservan su significado, el README documenta envoltura y taxonomía, `.venv/bin/python -m pytest -q` en verde y un solo commit.

### Tarea 15 — `cyii instruct --json`

**Commit:** `feat(cli): teach agents to use the cli`

Un agente que solo tiene el binario no sabe qué puede hacer. `instruct` se lo dice: estático, sin sesión, sin base de datos y sin red, igual que `guide`.

- **Generado desde el parser, no escrito a mano:** recorre `build_parser()` y publica cada comando con sus argumentos, qué devuelve y qué códigos puede dar. Si mañana se añade un comando, aparece sin tocar el texto.
- **Curado a mano** (constantes junto al código, como `GUIDE_TEXT`): los `flows` —la secuencia `auth set` → `sync` → `audit` → `leaks`, con `sync` marcado como el único paso que exige humano— y las `rules` —el CLI es de solo lectura contra el portal; no se imprime ni se pega una cookie en el chat; un exit 3 significa pedirle al humano una cookie nueva, no reintentar.
- **Forma:** `{"ok": true, "data": {"commands": [...], "error_types": [...], "flows": [...], "rules": [...]}}`, la misma envoltura de la Tarea 14.
- **Tests:** JSON válido; cada comando de `build_parser()` aparece en `commands` (test de consistencia, el que tiene valor); los seis códigos y sus tipos aparecen; menciona `auth set` y `sync`; sale 0 con `HOME` vacío, sin sesión y sin base de datos; no filtra secretos.

**Hecho cuando:** `cyii instruct --json` parsea, lista todos los comandos que el parser conoce, funciona sin sesión ni archivo, el suite está en verde y un solo commit.

### Tarea 16 — `SKILL.md` y la puerta de descubrimiento

**Commit:** `docs: add an agent skill for the cli`

El contrato le dice al agente **qué** puede hacer; todavía no sabe que existe. `SKILL.md` es la puerta: OpenCode y los clientes que leen skills lo cargan y saben cuándo usar `cyii`.

- **`SKILL.md` en la raíz**, con frontmatter YAML (`name: cyii`, `description` con los disparadores: consumo de agua, factura, fuga, contador, Canal de Isabel II) y cuerpo corto: cuándo usarlo, cuándo no, el paso humano de la cookie, el flujo, la tabla de errores con qué hacer en cada uno y la regla de privacidad. Apunta a `cyii instruct --json` como fuente de verdad en vez de duplicar la lista de comandos.
- **Consistencia con el parser:** todo `cyii <comando>` que mencione el `SKILL.md` tiene que existir en `build_parser()`. Es el test que impide que la skill envejezca en silencio.
- **README:** sección nueva "Para agentes" con `cyii instruct --json`, el `SKILL.md` y una frase que deje claro el límite: el agente hace `audit` y `leaks` solo; `sync` necesita a una persona para la cookie.
- **`cyii guide`:** una línea que menciona `instruct` y la skill para quien llegue por la terminal.
- **Tests:** el frontmatter se parsea sin PyYAML (lectura mínima de las líneas `clave: valor`); `name` y `description` existen; cada comando mencionado existe en el parser; el README menciona `SKILL.md` e `instruct`; no aparece ningún secreto.

**Hecho cuando:** OpenCode lista la skill, el test de consistencia pasa, el README y `guide` la mencionan, el suite está en verde y un solo commit.

## Fase 4 — no comprometida (MCP), con la autenticación ya cerrada

**"Recordarme" no existe**, comprobado el 2026-12-01 con dos pruebas independientes: la página de login servida sin sesión (181 KB, `GET /` con la UA de Chrome) no trae ni un solo `<input type="checkbox">` ni las cadenas `remember`, `recordar` o `mantener`, y la pantalla de acceso del portal lo confirma: perfil, NIF, contraseña y Entrar, nada más.

Tampoco hay token que refrescar: la sesión es la cookie de Liferay y el login exige reCAPTCHA Enterprise, así que no se renueva sin navegador. El keepalive **no** es un token: resetea el contador de inactividad y depende de que el Mac esté despierto.

Consecuencia: **el paso humano es irreducible**. El techo del producto es "mientras el Mac esté despierto"; tras dormir más de una hora hay que capturar otra cookie, y ningún adaptador cambia eso.

Queda un solo candidato, y no toca la autenticación:

- **`cyii-cli[mcp]`** como extra opcional del mismo paquete, con cinco tools (`status`, `sync` acotado, `audit`, `leaks`, `contracts`) y `cyii/mcp.py` con la stdlib (JSON-RPC 2.0 sobre stdio, sin SDK). Solo aporta descubrimiento y alcance: la capacidad ya está en el CLI. Al planificarlo hay que decidir si el extra rompe la promesa de cero dependencias —no lo hace, pero se documenta—.

---

## Estado de ejecución

Última actualización: 2026-11-30. Verificación: `.venv/bin/python -m pytest -q` → `245 passed, 4 deselected`.

| Tarea | Commit | Estado |
|---|---|---|
| 0 — Repo, esqueleto y TLS | `ed3ec0f` | hecho |
| 1 — Sesión | `80ffe3d` | hecho · verificado con sesión real (exit 0) |
| 2 — Captura de fixtures | `89667ec` | hecho · mecánica real en `fixtures-local/CAPTURE.md` |
| 3 — Contratos y p_auth | `c498dc7` | hecho |
| 4 — Consumo diario | `88752ca` | hecho |
| 5 — Consumo horario | `e32875f` | hecho · `Transport` con límite de 1 req/s |
| 6 — Almacén | `855d438` | hecho |
| 7 — Facturas | `acc4667` | hecho |
| 8 — `cyii sync` | `f767ca9` | hecho |
| 9 — Auditoría de factura | `feat(reports): audit invoices against metered consumption` | hecho |
| 10 — Fugas | `feat(reports): detect continuous night consumption` | hecho |
| 11 — Programación en macOS y README base | `docs: usage, launchd schedule and cookie refresh procedure` | hecho |
| 12 — Empaquetado, CI y README público | `chore: packaging, ci and public readme` | hecho |
| 13 — Documentación en el terminal (fase 2) | `feat(cli): document the CLI from the terminal` | hecho |
| 14 — Contrato JSON uniforme | `bcefb40` | hecho |
| 15 — `cyii instruct --json` | `d201e87` | hecho |
| 16 — `SKILL.md` y descubrimiento | `6b5231c` | hecho · skill visible y **usada en sesión limpia** |

Notas de ejecución:

- `0.3.0` (2026-12-04): `cyii consumption --days N [--contract ID|ALIAS]
  [--breakdown]` cierra el hueco que obligaba a un agente a leer el SQLite a
  mano para contestar "cuánto he consumido". Solo archivo: no toca sesión ni
  red. Prefiere la fila diaria y cae a la suma horaria por día, diciendo de
  dónde viene cada uno; `complete` avisa de que el total es un mínimo cuando
  faltan días. Verificado sobre el archivo real: 14 días → 1,787 m³, 14 con
  dato y 0 sin dato, coincidiendo con la suma horaria al cuarto decimal.
- `0.2.2` (2026-12-04), salido de la prueba con agentes: `sync` congela la
  fila diaria del día en curso. Un `sync` a media mañana guarda el consumo de
  esa mañana y `upsert_readings` no sobrescribe sin `--force`, así que el día
  queda corto para siempre. Probado: el 2-dic guardaba 0,00267 m³ mientras sus
  24 horas suman 0,08741. Arreglo: `store.refresh_readings()` reconcilia los
  **tres últimos días** solo cuando el valor difiere (una segunda pasada no
  toca nada), y el resto sigue protegido por la regla de no sobrescribir. Tres
  días cubren un fin de semana sin `sync`. Lo destapó un agente al que se le
  pidió el consumo de 14 días y contestó 1,715 m³ cuando eran ~1,80.
  Verificado en vivo el 2026-12-04 con `cyii sync --days 3`: reparó **dos**
  días, no uno (12-02 0,00267 → 0,08741 y 12-03 0,01482 → 0,12399), con
  `readings_new: 25, readings_updated: 2`; la segunda pasada dio `0/0`, `audit`
  siguió en 1 de 30 y `leaks` en `[]`. El total de 14 días queda en 1,7867 m³
  por las dos granularidades, que ahora coinciden.
- La leg `macos-latest / 3.9` del CI se retira (2026-12-03). No era un fallo
  del código: GitHub cancelaba el job sin llegar a asignarle runner
  ("the job was not acquired by Runner of type hosted"), y el historial enseña
  que la de 3.12 sí arrancaba casi siempre. Una leg que nunca empieza no
  aporta cobertura y solo entrena a ignorar el rojo.
- El mismo día, con la matriz ya reducida, la leg de macOS 3.12 también murió
  sin runner tras 15 minutos. Como `matrix` no existe en un `if` de job, macOS
  pasa a ser un job aparte con `if: github.event_name == 'workflow_dispatch'`:
  los pushes y PR los decide Linux (`ubuntu-22.04 / 3.9` y `ubuntu-latest /
  3.12`, que arrancan en 20 s) y macOS se lanza a mano desde la pestaña
  Actions. `macos-13` y `macos-14` están retirados, y `macos-15-intel` es la
  última imagen x86_64 y un pool más pequeño, así que no se usa como refugio.
  El test parsea la matriz y fija las dos combinaciones de Linux, el job de
  macOS y su condición.
- Judgment Day sobre `04faeca` (2026-12-03): dos jueces ciegos, cero hallazgos
  críticos y tres avisos confirmados por ambos, todos reproducidos por el
  orquestador. Corregidos en `0.2.1`: el README negaba ser de solo lectura, los
  errores de argparse con `--json` dejaban stdout vacío, `audit` sobre un
  archivo sin facturas devolvía `ok: true` con lista vacía (ahora `no_data`), un
  CSV con columna renombrada salía como `internal` en vez de 4, `auth status`
  aceptaba un 200 con portlet de login, el `no_data` de `leaks` no forzaba el
  sobre sin `--json`, `audit --contract` desconocido devolvía una lista vacía,
  un `--days` absurdo desbordaba a `internal`, `~/cyii-data` se creaba 0755 y
  `nights_with_data` cambiaba de significado. El juicio no otorga permiso de
  entrega: publicar sigue siendo decisión de Michel.

- Verificado el camino agente en **sesión limpia** (2026-12-02): sin nombrar el CLI en el prompt, una sesión nueva encontró la skill y ejecutó `sync --days 2` (1 contrato, 0 lecturas nuevas —el archivo ya estaba al día—) y `audit` (30 facturas, 1 marcada), coincidiendo con la ejecución de control. No hizo falta explicarle nada: `SKILL.md` e `instruct` bastaron. Observación: el agente usó la salida **humana**, no `--json`, así que el contrato de máquina sigue verificado por tests y por ejecuciones dirigidas, pero no por uso espontáneo.

- Cerrado el frente "Recordarme" (2026-12-01): la página de login servida sin sesión (181 KB) no tiene ni un checkbox ni las cadenas `remember`/`recordar`/`mantener`, y la pantalla de acceso muestra solo perfil, NIF, contraseña y Entrar. Como la sesión es una cookie de Liferay y el login exige reCAPTCHA, no hay nada que refrescar. El keepalive es el techo del producto, no un puente hacia otra cosa; el README y `cyii guide` dejan de prometer "Recordarme".

- Operativo (2026-12-01): los LaunchAgents ejecutan el binario instalado con `pipx`, no el checkout, porque TCC no deja que launchd lea `~/Documents`. Eso convierte el binario en una **foto**: hay que `pipx reinstall cyii-cli` tras cada cambio que deba llegar al job. Ya mordió una vez —pipx servía `0.1.0` con el repo en `0.2.0`—; reinstalado a `0.2.0` y anotado en el README.

- Decisiones de la Tarea 16 (`SKILL.md`): el archivo canónico vive en la raíz del repo y `.agents/skills/cyii/SKILL.md` es un **symlink relativo** a él, porque OpenCode descubre proyectos por `.agents/skills/<nombre>/SKILL.md` y un `SKILL.md` suelto en la raíz no se autodescubre. Comprobado en la sesión: el skill `cyii` aparece en la lista de skills disponibles. El test de consistencia recorre `build_parser()` por su cuenta y exige que todo `cyii <comando>` mencionado exista; otro test comprueba que el symlink resuelve al archivo canónico. El frontmatter se parsea a mano (líneas `clave: valor`), sin PyYAML, para no romper la promesa de cero dependencias.

- Decisiones de la Tarea 15 (`instruct`): el mapa se genera walkeando `build_parser()` y detectando hojas por `get_default("func")`, así que un comando nuevo aparece sin tocar el texto. `--json` sobra: `instruct` es JSON por naturaleza y emite la envoltura siempre, igual que `leaks`. Se omiten `--json`, `--help` y `--version` de la lista de opciones para no repetirlos en cada comando. El mapa entero son unos 4 KB. El test de consistencia hace su propio recorrido del parser en vez de reutilizar el de `cli.py`, para no comprobar el generador contra sí mismo.

- Decisiones de la Tarea 14 (contrato JSON): `cyii/contract.py` calcula `retryable` y `human_fix` a partir del tipo de error, y `_finish` garantiza **exactamente un** objeto en stdout con `--json`, también en fallos. El `--json` global usa `default=argparse.SUPPRESS`; sin eso el subparser pisa con `False` el valor que ya capturó el parser principal y `cyii --json audit` lo perdería. El cambio es incompatible a propósito: la carga de `sync`, `audit` y `leaks` pasa dentro de `data` y la versión sube a `0.2.0`. `leaks` emite la envoltura siempre y `--json` es un no-op documentado. Los seis códigos de salida no cambian. `_error` guarda el sobre de fallo en estado de módulo y el mensaje humano sigue en stderr.

- La Fase 3 (Tareas 14–16) se planifica el 2026-11-30 tras revisar el ecosistema: `naturgy_cli` e `ivorpad/mercadona-cli` **no** tienen MCP y el agente los usa por shell leyendo JSON; `berendgort/mercadona-cli` publica MCP como extra y `instruct --json`; `open-supermarkets` ofrece CLI · HTTP · MCP · Skills sobre un núcleo. Decisión: contrato primero, descubrimiento después, MCP al final y opcional. El paso humano de `sync` no se toca en esta fase.

- Los huecos del archivo son del portal, no de la petición (2026-11-30): pedido el 19–25 de agosto y el 26 de agosto–1 de septiembre, el portal responde 200 con un CSV válido y **solo la cabecera**, mientras la ventana de control 3–9 de septiembre devuelve las filas con su `Periodo` exacto. Mismo código, misma sesión, mismo contrato. La retención no lo explica: el 15–18 de agosto es más antiguo y sí se sirve. El corte va del 18 de agosto a media mañana al 3 de septiembre y parece una caída de telelectura, pero eso ya no es demostrable desde el CLI. Documentado en `cyii guide` ("Si faltan días") y en el README; `audit` ya lo marca `s/d` y `leaks` `insufficient`.

- La hora del consumo horario es la del contador, no la del grifo (2026-11-30): verificado con dos pruebas sobre datos reales. Una llegada a casa a las 21:05 aparece en el cubo `22:00`, y los días de vacaciones del 14 al 17 de noviembre bajan a 1,6–2,1 L/día con las 24 horas servidas por el portal. Conclusión: el cubo `22:00` son las 21:00–22:00, así que hay que restar una hora para leerlo como hora de reloj, y el total diario hereda ese corte en la medianoche. Documentado en `cyii guide`, el README y el docstring de `parse_hourly_csv`; no afecta a `audit` ni a `leaks`.

- Decisiones de la Tarea 13 (documentación en el terminal): el `epilog` del parser principal y el texto de `cyii guide` viven como constantes en `cyii/cli.py` (`USAGE_EPILOG`, `EXIT_CODES_HELP`, `GUIDE_TEXT`) para que `--help` y el manual no puedan divergir del código; el parser principal usa `RawDescriptionHelpFormatter` para que los ejemplos y la tabla de códigos no se reflowen, mientras que los subcomandos conservan el formatter por defecto porque solo llevan un párrafo. Cada subcomando —incluidos `auth status`, `auth set`, `contract alias` y `debug dump`— gana `description=` propia que dice qué hace, no solo qué opciones acepta. `cyii guide` no toca ni la sesión ni la base de datos: es texto estático, y un test guarda una cookie real en un `HOME` falso y comprueba que no aparece en la salida. La tabla de comandos del README gana la fila de `guide`.

- La Tarea 13 (documentación en el terminal) entra como fase 2, después del plan original. Se ataca en una sesión nueva, siguiendo el mismo protocolo. Pendiente operativo aparte: el experimento de keepalive de la cookie (pings cada 10 min) seguía corriendo con la sesión de las 19:05; el log está en `~/cyii-data/keepalive-test.log` y el `LaunchAgent` sigue sin instalar hasta confirmarlo.

- Cookie: confirmado el 2026-12-01 con 30 pings cada 10 minutos — la sesión de las 19:05 aguantó más de 5 horas, cuando sin usarla moría en ~70 min. Es un timeout por inactividad, no un límite absoluto. `launchd/local.cyii.keepalive.plist` está **instalado** (`last exit code = 0`). Dos lecciones: macOS no deja que launchd lea `~/Documents` (TCC, "Operation not permitted"), así que los dos plists apuntan a `__CYII_BIN__`, el binario instalado con `pipx`, no al checkout; y launchd no corre con el Mac dormido, así que una siesta de más de una hora sigue caducando la sesión.

- `cyii contract alias NOMBRE [--contract ID|ALIAS] [--clear]` (2026-11-30): rellena la columna `contracts.alias`, que hasta ahora estaba muerta, y `leaks` la devuelve en el JSON (`"alias": "casa"`); `audit --contract` acepta id o alias. `meter_diameter_mm` sigue sin fuente y sin uso.

- `leaks` ya no confunde "limpio" con "sin datos" (2026-11-30): cada contrato sin una semana completa de noches con lectura devuelve `{"insufficient": true, "nights_with_data": N}`, así que una lista vacía solo puede significar "comprobado y limpio".
- El CI sube a `actions/checkout@v7` y `actions/setup-python@v7` (se va el aviso de Node 20) y el README lleva badge de tests.

- Regla de `audit` ampliada el 2026-11-30, tras la validación con datos reales: el portal deja días sin servir (comprobado dos veces: ventanas de 30 días devuelven 28, 25, 16 y 27 filas de 30, y el CSV crudo viene bien formado), así que exigir el periodo completo dejaba la auditoría muda. Ahora, con huecos, se marca solo el **sobreconsumo demostrable** —lo ya medido supera lo facturado y los días que faltan solo pueden subirlo— y la desviación se muestra como `≥`; el defecto de facturación con huecos sigue en `s/d` porque los días perdidos podrían explicarlo. Caso real que lo motivó: factura 06/07–02/09/2026, estimada, 3 m³ facturados frente a ≥4,23 m³ medidos en 41 de 59 días.

- CI estrenado el 2026-11-30 en `github.com/michelgoni/cyii-cli` (repo público, `main`). Primer run: 3 de 4 combinaciones verdes; `ubuntu-latest / 3.9` falló porque `ubuntu-latest` ya es Ubuntu 26.04 y `actions/python-versions` no tiene Python 3.9 x64 para esa imagen. La pata 3.9 de Ubuntu pasa a `ubuntu-22.04`; el resto sigue en `ubuntu-latest` y `macos-latest`. Segundo hallazgo del CI: en Linux el Python del toolcache no trae raíces por defecto y `/etc/ssl/cert.pem` no existe, así que `build_ssl_context` ahora prueba los bundles habituales (`ca-certificates.crt` en Debian/Ubuntu, `ca-bundle.crt` en RHEL, `ca-bundle.pem` en openSUSE) antes de rendirse.

- Decisiones de la Tarea 12 (empaquetado, CI y README): el PEM se movió de `certs/` a `cyii/certs/` y se declara `packages = ["cyii", "cyii.certs"]` con `package-data`; sin eso setuptools avisaba de que `cyii.certs` se ignoraba y el wheel salía **sin** el intermedio TLS, con lo que `pipx install` habría fallado en la primera conexión. Comprobado: el wheel incluye `cyii/certs/sectigo_ov_r36.pem`, y en un venv limpio solo se instala `cyii-cli`, `cyii --version` responde `cyii 0.1.0` y `build_ssl_context()` carga el intermedio. `--version` sale de `cyii.__version__`. CI: matriz ubuntu/macos × 3.9/3.12, solo `pip install pytest` y `python -m pytest -q`; los `live` quedan fuera por `addopts`. Auditoría de datos personales del plan: limpia; los únicos números de 8+ dígitos son los sintéticos (`999999999`, `888888888`, `2700000000xx`) y `JSESSIONID` solo aparece en prosa y en valores falsos de test. Los ejemplos del README se comprobaron contra la salida real de `audit`, `sync` y `leaks`.

- Decisiones de la Tarea 11 (launchd y README): el plist va como **plantilla** con `__CYII_REPO__` y `__CYII_HOME__` en vez de la ruta absoluta real, porque commitear `/Users/<usuario>` mete un dato personal en un repo que se publica y haría fallar la auditoría de datos personales de la validación final; el README trae el `sed` que sustituye los dos marcadores y deja rutas absolutas, que es lo que launchd exige porque no expande `~`. La sesión no sobrevive la noche, así que el job **no** se ha instalado en `~/Library/LaunchAgents/`; el README lo dice y manda `sync` a mano. Tests nuevos en `tests/test_launchd.py`: el plist se parsea con `plistlib` y se comprueban `Label`, argumentos, horario 9:17, rutas sin `/Users/` ni `~`, y que el README documente instalación, desinstalación, cookie y los seis códigos de salida.

- Decisiones de la Tarea 10 (`leaks`): `reports.detect_leaks` solo mira lecturas **horarias** (una lectura diaria no puede demostrar consumo nocturno); el valor del día es el **mínimo** de las 02:00, 03:00 y 04:00, que es donde una fuga aparece como suelo; el umbral es estrictamente `> 0,005 m³`, así que justo el umbral no marca; un día sin lecturas nocturnas **rompe** la racha (no se interpola ni se asume nada); con varias rachas se informa la más larga y, en empate, la más reciente; `--days < 7` es error de uso (exit 2) porque en menos días no caben 7 noches consecutivas; la salida es siempre un array JSON, `[]` si no hay sospecha, y el campo `contract` es el id guardado porque `sync` todavía no rellena `alias`.

- Decisiones de la Tarea 9 (`audit`): `reports.audit_invoices` compara cada factura guardada con la suma de lecturas archivadas de su periodo; la desviación **solo** se emite si el archivo cubre todos los días del periodo (media cobertura parecería un error de facturación); prefiere lecturas diarias y solo cae a las horarias cuando no hay diarias, para no sumar dos veces el mismo agua; se marca `|desviación| > 5 %` comparando el valor **redondeado a un decimal**, así una desviación que se muestra como `5,0 %` no dispara la alarma; el coste queda fuera por decisión del plan: el documento oficial de tarifas 2026 (Orden 2107/2025, BOCM 31-05-2025) es un PDF de 5 MB, el proyecto es solo stdlib y no tiene parser de PDF, y el cálculo real exigiría el diámetro del contador y el reparto estacional que el archivo no guarda. `cyii audit [--contract ID] [--json]`; sin archivo sale 1 y pide `cyii sync`; las facturas sin lecturas suficientes se muestran como `s/d` y se cuentan aparte.

- La 3 y la 4 se hicieron en paralelo por decisión de Michel; los commits conservan el orden del plan.
- Decisiones de la Tarea 8 (`sync`): la orquestación vive en un módulo nuevo, `cyii/sync.py`, para que `cli.py` siga siendo argparse y el flujo sea testeable sin red; `fetch_daily` reutiliza el mismo protocolo que `fetch_hourly` (POST del `buscaForm` + GET del CSV) partiendo rangos >30 días y compartiendo `_csv_for_range`; las facturas se registran con `store.upsert_invoices`, que recibe mapeos de columnas y conserva el `pdf_path` ya guardado si la fila nueva no trae uno; «factura nueva» = id que no existía en la tabla, «descargada» = PDF que no estaba en disco; `huecos` cuenta días sin lectura **diaria** en la ventana pedida; `--quiet` calla solo si no hay lecturas ni facturas nuevas ni descargas; con más de un contrato se selecciona cada uno y se vuelve a pedir la página de facturas, con uno solo se usa la primera.
- Decisiones de la Tarea 7 (facturas): la tabla se parsea por **nombre de columna**, no por posición, para que un reordenado del HTML no rompa; la fila se identifica por las columnas `FACTURA`/`CONTRATO`, nunca por el `id` del `<tr>` (que repite el contrato); el PDF se localiza por el texto del enlace (`Descarga en PDF`), no por `_facturaId`, que llega cifrado y no coincide con el número visible; el PDF se valida antes de sustituir nada (`Content-Type: application/pdf` y cabecera `%PDF`), porque el portal responde 200 con la página de login cuando la sesión caduca; se salta la descarga si el fichero ya existe y no se pasa `force`; `parse_number` y `raise_for_failure` pasan de privadas a públicas en `consumption.py` para no duplicar el parseo decimal ni el mapeo de códigos de salida.
- Decisiones de la Tarea 6 (almacén): `ts` se guarda como texto ISO 8601 (`2027-01-01` diario, `2027-01-01T03:00:00` horario); `PRAGMA user_version = 1` y `SchemaError` si el fichero viene de una versión más nueva; el fichero se crea con permisos `0600` y el directorio con `0700`; `upsert_readings` acepta `force` (la bandera `--force` de la CLI llega con `sync`), deduplica por timestamp dentro del lote y no toca valores ya guardados; `gaps` devuelve días sin fila de esa granularidad.
- Corrección de datos del plan en `b0c2e16` (contrato, CSV en litros con punto decimal, facturas sin paginación de servidor, EST en la columna `CÁLCULO`).
- Medido en la Tarea 11 (2026-11-30): la sesión capturada el 29 a las 18:16 ya no abre la zona privada el 30 (`bin/cyii auth status` → exit 3). Por tanto el `LaunchAgent` **no se instala**: el plist se queda como plantilla en `launchd/` y el README manda lanzar `cyii sync` a mano tras el login.
- Publicación pendiente de decisión de Michel (checklist de la Tarea 12): el agente no crea remoto ni hace `git push`. Las validaciones que necesitan sesión real (`sync` deja filas, segunda pasada sin novedades, `audit` y `leaks` sobre datos reales) quedan para cuando haya cookie fresca.
- La Tarea 5 se verificó sin red (transporte falso) y después en vivo: 165 lecturas en 7 días y 951 en 40 días (dos ventanas), timestamps únicos. Tres hallazgos del intento en vivo:
  - el portal responde **200 con la página de login** cuando la sesión caduca (ahora exit 3, no fallo de formato);
  - el portlet de telelecturas **exige todos los campos del formulario** en el POST: con un subconjunto se rompe su estado de sesión y el portlet desaparece de la página;
  - cuando recibe demasiadas peticiones seguidas **no devuelve 429**: devuelve su página de login o un 401, indistinguible de una cookie caducada. De ahí que `Transport` respete 20 peticiones/minuto y que `auth status` reintente una vez antes de declarar la sesión muerta.

## Validación final

- `.venv/bin/python -m pytest -q` en verde, sin red.
- Un `cyii sync` real deja filas en `~/cyii-data/cyii.db` y al menos un PDF.
- Repetir `cyii sync` inmediatamente: **cero** filas nuevas.
- `cyii audit` y `cyii leaks` sobre datos reales sin excepciones.
- `pip install -e .` en un venv limpio instala y `cyii --version` responde, sin bajar ni una dependencia.
- `python3 scripts/smoke.py` en verde: archivo inexistente, base corrupta y alias de ida y vuelta.
- `git check-ignore -v fixtures-local/` confirma que las capturas reales no se publican, y la auditoría de datos personales sale limpia.
- Ningún log, fixture ni commit contiene cookies, contraseñas ni datos personales.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| La sesión caduca y el `sync` falla a diario | **Medido:** caduca por inactividad (~70 min), no por reloj. El keepalive (`local.cyii.keepalive`, un ping cada 10 min) la mantiene con el Mac despierto; sin él, `sync` manual tras el login |
| El Mac está dormido más de una hora | **Sin solución:** el portal no ofrece "Recordarme" (comprobado 2026-12-01) y la cookie no se renueva sin navegador. `launchd` no corre dormido, así que toca volver a capturarla |
| El portal cambia el HTML | Código 4 explícito + fixtures que fallan en local |
| Cortes de conexión intermitentes | Reintento único con backoff, ya previsto en `http.py` |
| Liferay rota el `p_auth` entre páginas | Extraerlo de la página que se va a usar, nunca cachearlo |
| El repo vive en `~/Documents`, protegido por TCC | **Pasó** (2026-12-01): launchd no puede leer `~/Documents` y el job moría con "Operation not permitted". Los dos plists apuntan a `__CYII_BIN__`, el binario instalado con pipx, fuera de las carpetas protegidas |
| Cambio de tarifa en 2027 | Tabla en JSON con año en el nombre; no incrustar números en el código |
| Si el portal cambia, rompe a usuarios ajenos | Código 4 con mensaje claro y README con instrucciones de re-captura; asumir que habrá issues |

## Fuera de alcance

Pagos, altas y bajas, comunicación de lectura, cambio de titulares, notificaciones push, integración con Home Assistant (ya existe y no la tocamos).
