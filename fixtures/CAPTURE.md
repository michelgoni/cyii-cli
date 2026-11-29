# Fixtures sintéticos

Estos ficheros imitan la forma real del portal (etiquetas, selectores,
separadores, formatos de fecha y de número) con **valores inventados**. Las
capturas reales viven en `fixtures-local/`, que está en `.gitignore` y nunca se
publica: una captura real "anonimizada" seguiría conteniendo el patrón de consumo,
las fechas y el número de contador de una persona.

Reglas que se aplicaron al construirlos:

- contrato `999999999`, contador `X00XX00SYN0P`, dirección `CALLE FICTICIA 001`;
- fechas desplazadas a 2026-2027, sin relación con las reales;
- ids de factura, tokens de portlet, `p_auth` y parámetros cifrados inventados con
  el mismo formato y longitud que los reales;
- HTML recortado a lo que el CLI necesita leer (formularios, tabla, enlaces de
  exportación); no es una copia de la página real.

| Fichero | Qué representa |
|---|---|
| `consumo_diario.csv` | Export CSV con `Frecuencia=DIARIA`: 30 filas, 2027-01-01..2027-01-30, suma 9306.25 litros |
| `consumo_horario.csv` | Export CSV con `Frecuencia=HORARIA`: 48 filas, 2027-01-05 y 2027-01-06, horas 00-23 |
| `consumo_page.html` | Página `/group/ovir/consumo`: formulario `buscaForm` (fechaDesde/fechaHasta/periodicidad/contratosFiltro), `Liferay.authToken`, enlace de export CSV y aviso de 30 días |
| `facturas_page.html` | Página `/group/ovir/facturas-y-consumo`: tabla de 4 facturas, columna `CÁLCULO` con `DIFERENCIA DE ÍNDICES` y `ESTIMACIÓN`, botón `#moreItems1`, enlaces de PDF con parámetros cifrados y export XLS/XML |

## Formato del CSV (igual en los dos)

```
"Contrato","Dirección","Contador","Frecuencia","Periodo","Fecha/Hora","Consumo (litros)"
"999999999","CALLE FICTICIA 001 PISO 1 LETRA A 28000 MADRID MADRID","X00XX00SYN0P","DIARIA","2027-01-01/2027-01-30","01/01/2027","213.25"
```

- todas las columnas entrecomilladas, separadas por coma, saltos `LF`, sin BOM;
- consumo en **litros** con **punto** decimal;
- `Periodo` en `yyyy-mm-dd/yyyy-mm-dd`;
- `Fecha/Hora` en `dd/mm/yyyy` (DIARIA) o `dd/mm/yyyy HH` (HORARIA, 24 h).

Los detalles del portal real, incluidos los cinco puntos que estaban sin
verificar, están en `fixtures-local/CAPTURE.md` (privado).
