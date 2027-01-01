# M1 - Crawler

## Responsables

- Desarrollo: Christian Ayala.
- Revisión prevista: Jhonn Saeteros.
- Issue: #1.
- Estado: implementación y pruebas locales; revisión de un compañero pendiente.

## Objetivo y alcance

Descubrir fichas de Books to Scrape recorriendo los enlaces de paginación.
M1 guarda páginas del catálogo. M2 descarga las fichas individuales a partir
de urls.csv. No se descargan imágenes ni páginas externas.

## Entrada y salidas

La entrada predeterminada es https://books.toscrape.com/.
El comando desde la raíz del repositorio es

~~~powershell
python -m src.crawler
~~~

La ejecución en línea requiere coordinar las solicitudes con el equipo y
comprobar las indicaciones del sitio. El programa consulta robots.txt y aplica
las restricciones reconocidas de acceso y pausa. La pausa predeterminada
es de al menos un segundo entre solicitudes de esta instancia. El equipo
debe coordinar las pausas entre procesos y con otros grupos.

- data/raw/catalogue/ conserva los bytes HTML de las páginas de catálogo.
- data/processed/urls.csv contiene las fichas descubiertas.
- data/processed/crawler_report.json registra páginas, duplicados, enlaces
  descartados, errores, rutas y cobertura de descubrimiento.
- En un recorrido incompleto se generan urls.partial.csv y
  crawler_report.partial.json. Revisar el error antes de repetir.

Los archivos de una ejecución pueden sobrescribirse al repetirla. Para
conservar capturas anteriores, usar otras rutas con --salida y --html.
--intervalo permite aumentar la pausa. --esperados ajusta el total usado
para calcular cobertura, cuyo valor inicial es 1000.

## Contrato propuesto para M2

CSV UTF-8, separado por comas, con encabezado en este orden

~~~csv
doc_id,source_url,catalogue_url,discovered_at
~~~

| Campo | Significado |
|---|---|
| doc_id | SHA-256 hexadecimal completo de la URL normalizada, codificada en UTF-8 |
| source_url | URL absoluta de la ficha |
| catalogue_url | URL del catálogo donde se encontró por primera vez |
| discovered_at | Fecha de descubrimiento en ISO 8601 con zona UTC |

La normalización elimina espacios externos y fragmentos, convierte esquema
y autoridad a minúsculas y conserva ruta y consulta. Una URL normalizada
produce una fila. M2 debe conservar doc_id y utilizar source_url para
descargar la ficha. Confirmar el contrato con Jhonn durante la revisión.

## Comportamiento y aceptación

- Resolver enlaces relativos y seguir la paginación hasta el final.
- Admitir únicamente fichas y páginas de catálogo del mismo origen.
- Evitar duplicados y detenerse ante ciclos, errores HTTP, páginas sin fichas
  o contenido inesperado. No marcar estos recorridos como completos.
- Registrar el resultado parcial y comparar las fichas descubiertas con las
  anunciadas. Un recorrido terminado no garantiza por sí solo cobertura total.
- Detenerse ante HTTP 429 o 503 y revisar Retry-After antes de repetir.

## Pruebas

Desde la raíz del repositorio

~~~powershell
python -m pytest tests/test_crawler.py tests/test_crawler_m1.py -v
~~~

Las pruebas usan HTML guardado o respuestas simuladas. Cubren paginación,
enlaces relativos, duplicados, ciclos, enlaces externos, errores HTTP,
pausas, robots.txt y exportación CSV. La ejecución completa en línea debe
coordinarse y sus resultados reales quedan pendientes de registrar.
