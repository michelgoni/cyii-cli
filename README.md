# cyii

CLI de solo lectura para archivar el consumo de agua (diario y horario), la
lectura del contador y las facturas PDF de la Oficina Virtual del Canal de
Isabel II, y responder preguntas sobre ese histórico.

## Qué hace y qué no hace

- Archiva en local el consumo diario y horario, las lecturas y las facturas en
  PDF, y los deja en SQLite (`~/cyii-data/cyii.db`) y en `~/cyii-data/invoices/`.
- **Solo lectura**: consulta y descarga. No paga, no tramita, no da de alta ni de
  baja nada y no comunica lecturas.
- **No guarda tu contraseña**: no la pide. Consume una cookie de sesión que
  capturas del navegador donde ya estás logueado.

## Requisitos

- Python 3.9 o superior (macOS o Linux; Windows no se prueba).
- Cero dependencias: solo la biblioteca estándar. No hace falta `pip install`.

## Puesta en marcha

```bash
git clone <url-del-repo> CIIICLI
cd CIIICLI
bin/cyii --help
```

No hay que instalar nada para probarlo: `bin/cyii` arranca desde el propio
checkout.

## La cookie: el único paso manual

La Oficina Virtual es Liferay con un portlet de login protegido por reCAPTCHA,
así que el CLI no puede (ni debe) loguearse solo. La cookie se copia del Chrome
donde ya estás dentro:

1. Abre <https://oficinavirtual.canaldeisabelsegunda.es> en Chrome e inicia sesión.
2. `⌥⌘I` → pestaña **Network** → recarga → clic en cualquier petición al dominio.
3. En **Request Headers**, copia el valor entero de la cabecera `Cookie`.
4. En la terminal:

   ```bash
   pbpaste | bin/cyii auth set
   bin/cyii auth status
   ```

`auth set` valida la cookie contra el portal **antes** de guardarla; si no abre
la zona privada, no escribe nada y sale con código 3. La sesión se guarda en
`~/Library/Application Support/cyii/session.json` con permisos `0600`.

**La sesión caduca.** Medido en este Mac: una cookie capturada por la tarde ya no
abría la zona privada al día siguiente. Captura una cookie nueva antes de cada
`sync`; `auth status` te dice si la que tienes sigue viva.

## Comandos

| Comando | Qué hace |
|---|---|
| `cyii auth status` | Comprueba si la cookie guardada sigue viva. |
| `cyii auth set` | Lee una cookie de stdin, la valida y la guarda. |
| `cyii sync [--days N] [--json] [--quiet] [--force]` | Archiva contratos, los últimos `N` días de consumo (por defecto 2) y las facturas nuevas. |
| `cyii audit [--contract ID] [--json]` | Compara cada factura con el consumo medido de su periodo y marca desviaciones > 5 %. |
| `cyii leaks [--days 14]` | Busca consumo nocturno continuo (posible fuga) y lo devuelve en JSON. |
| `cyii debug dump --page consumo\|facturas --out DIR` | Guarda el HTML (y el CSV) tal cual llega, para diagnóstico. |

## Códigos de salida

| Código | Significado |
|---|---|
| `0` | Todo bien. |
| `1` | Error genérico (disco, base de datos, red inesperada). |
| `2` | Uso incorrecto de la CLI. |
| `3` | Sesión caducada o cookie inválida: captura una nueva. |
| `4` | El portal devolvió un HTML o un formato que no se entiende. |
| `5` | Bloqueado o limitado por el portal: espera y reintenta. |

## Programación diaria (macOS, launchd)

`launchd/local.cyii.sync.plist` es una **plantilla**: launchd no expande `~`,
así que las rutas tienen que ser absolutas y llevan dos marcadores que se
sustituyen al instalarla.

```bash
REPO="$HOME/Documents/repos/CIIICLI"
sed -e "s|__CYII_REPO__|$REPO|g" -e "s|__CYII_HOME__|$HOME|g" \
  launchd/local.cyii.sync.plist > ~/Library/LaunchAgents/local.cyii.sync.plist

launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.cyii.sync.plist
launchctl kickstart -k gui/$(id -u)/local.cyii.sync   # prueba inmediata
launchctl print gui/$(id -u)/local.cyii.sync | head -20
```

El trabajo corre a las 9:17 y deja la salida en `~/cyii-data/sync.log` y los
errores en `~/cyii-data/sync.err`.

**No está instalado por defecto**, y no deberías instalarlo mientras la sesión
no aguante la noche: con la cookie caducada el `sync` sale con código 3 y no
archiva nada. Mientras tanto, lanza `bin/cyii sync` a mano después de iniciar
sesión en el navegador.

Para desinstalarlo:

```bash
launchctl bootout gui/$(id -u)/local.cyii.sync
rm ~/Library/LaunchAgents/local.cyii.sync.plist
```

## Datos

- Base de datos: `~/cyii-data/cyii.db` (permisos `0600`).
- Facturas: `~/cyii-data/invoices/YYYY-MM-DD_<id>.pdf`.
- Sesión: `~/Library/Application Support/cyii/session.json` (permisos `0600`).

## Licencia

MIT. Ver [LICENSE](LICENSE).
