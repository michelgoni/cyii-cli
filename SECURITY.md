# Seguridad

`cyii` lee la Oficina Virtual del Canal de Isabel II con la sesión de una persona
y guarda su consumo, sus lecturas y sus facturas en el disco. Este documento dice
qué protege, qué no, y cómo avisar de un fallo.

## Avisar de una vulnerabilidad

No abras un issue público: el aviso llegaría antes a cualquiera que a quien puede
arreglarlo. Usa el **GitHub Security Advisory privado** del repositorio (*Security
→ Report a vulnerability*).

Incluye la versión (`cyii --version`), qué falla, cómo reproducirlo y el impacto
que le ves. No pegues cookies reales, `session.json`, números de contrato ni
direcciones: basta un ejemplo inventado. Este proyecto no tiene bug bounty.

## Qué guarda y con qué permisos

- **La sesión** (`session.json`): la cookie del portal, con permisos `0600` y en un
  directorio `0700`. En macOS, `~/Library/Application Support/cyii/`; en Linux,
  `~/.config/cyii/`. Se escribe de forma atómica (temporal + `chmod` + rename).
- **El archivo** (`~/cyii-data/`): `cyii.db` (SQLite, `0600`) y los PDF de las
  facturas en `invoices/`. Lleva consumo, lecturas, importes y el número de
  contrato.
- **Nunca guarda la contraseña.** El login es manual y está detrás de reCAPTCHA
  Enterprise: el CLI no lo automatiza ni pide la contraseña. Solo reutiliza una
  cookie ya iniciada en el navegador (`auth set` por stdin) o en un Chrome con el
  depurador abierto (`auth grab`).
- Al leer la sesión, el archivo se abre con `O_NOFOLLOW` y se comprueba su modo en
  el descriptor abierto: si no es `0600`, se rechaza en vez de usarlo.
- La sesión dura **45-50 minutos** (medido el 2026-12-10): es un tope del portal,
  ningún keepalive la mantiene. Tras caducar no se recupera sola.
- La cookie nunca se imprime, ni en errores, ni en logs, ni en el JSON. El portal
  a veces la rota a mitad de una operación y el valor nuevo se guarda sin mostrarlo.

## Qué sale de tu máquina

- Solo peticiones HTTPS a `oficinavirtual.canaldeisabelsegunda.es`. No hay
  telemetría, analítica, actualizaciones automáticas ni servicios de terceros.
- Las URLs que salen del HTML del portal (CSV, PDF, `action` de formularios) se
  validan contra el mismo origen antes de mandar la cookie. Un enlace externo
  hace que `sync` salga con código 4 en vez de seguirlo.
- La verificación TLS nunca se desactiva. El intermedio que el portal no envía
  viaja dentro del paquete (`cyii/certs/sectigo_ov_r36.pem`).
- El ritmo está limitado a 1 petición por segundo y 20 por minuto.
- No se siguen redirecciones a ciegas: una respuesta 3xx se trata como sesión
  caducada.

## Solo lectura

El CLI consulta y descarga. No paga, no tramita, no comunica lecturas, no da de
alta ni de baja contratos y no cambia nada en la cuenta del usuario.

## `auth grab` y Chrome con depurador

`auth grab` se conecta al puerto de depuración remota de un Chrome (por defecto
`http://127.0.0.1:9222`) para leer las cookies del portal. Mientras un Chrome esté
abierto con `--remote-debugging-port`, cualquier programa de la máquina puede
controlarlo, incluida la sesión del portal que tenga dentro.

- Úsalo con un perfil dedicado (el patrón recomendado es un directorio aparte,
  como `~/.hermes/chrome-debug`), no con tu perfil de uso diario.
- No expongas ese puerto a la red: debe escuchar solo en `127.0.0.1`.
- Ciérralo cuando termines.

## Servidor MCP (`cyii mcp`)

`cyii mcp` habla JSON-RPC por stdin/stdout y solo lee el SQLite local. No usa la
red, no lee la sesión y no tiene herramientas que escriban nada. Aun así, sus
respuestas llevan el número de contrato y el consumo del usuario: son datos
personales, y el cliente MCP puede enviarlos al modelo que use. No lo publiques
detrás de un socket de red: es un servidor de stdio para tu propia máquina.

## Archivo local y agentes

- Los JSON de `audit` y `leaks` llevan el número de contrato. Para resumirlos,
  usa el alias (`cyii contract alias casa`).
- En `fixtures/` solo hay datos inventados; las capturas reales del portal van a
  `fixtures-local/`, que está en `.gitignore` junto con `*.db`, `*.pdf` y
  `session.json`.
- Quien pueda leer tu carpeta de usuario puede leer la sesión y el archivo. `0600`
  protege de otros usuarios de la máquina, no de malware que corra como tú ni de
  una copia de seguridad sin cifrar.

## Fuera de alcance

- Vulnerabilidades de la web del Canal de Isabel II o de su autenticación.
- Suplantación o phishing.
- Un dispositivo o cuenta ya comprometidos, o alguien con tu usuario y acceso al
  disco.
- El uso de la sesión por parte de un agente al que se le haya pasado: el CLI
  evita filtrarla, pero la sesión es del usuario y la web solo ve una persona
  conectada.

## Versiones cubiertas

La última versión publicada (0.5.x). Arreglos de seguridad se publican como una
versión nueva con su nota en el README; si usas una copia antigua, actualiza.
