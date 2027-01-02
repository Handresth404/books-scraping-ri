# M6 - Construcción del corpus

## Responsables y alcance

- Desarrollo: Francis Bravo.
- Revisión prevista: Jhonn Saeteros.
- Estado: especificación, implementación y pruebas locales; integración y revisión cruzada pendientes.

Construir corpus comparables de Books to Scrape a partir de fichas HTML locales.
No descargar páginas ni imágenes, no volver a extraer datos que corresponden a
M3/M4 y no incorporar inferencias sin aprobación humana de M5.

Fuentes: `docs/guia-equipo.md` y `docs/data_dictionary.md` en las ramas del
equipo. El notebook original `05_web_scrapping.ipynb` aún no estuvo disponible;
contrastar estos contratos con el profesor y con M2–M5/M7 antes de integrar.

## Contratos de entrada

Cada archivo CSV se codifica en UTF-8, con encabezado. Se preserva el
`doc_id` estable de M1 (SHA-256 de la URL normalizada); no se recalcula.

| Archivo predeterminado | Campos mínimos / restricción |
|---|---|
| `data/processed/urls.csv` | `doc_id,source_url`. Universo descubierto por M1, una fila por ID. Verificar aparte que M1 haya terminado el recorrido completo. |
| `data/processed/crawl_log.csv` | `doc_id,html_path,status` (ruta y estado de la ficha M2 final descargada). Se aceptan alias de interoperabilidad de ruta: `local_path,path,file_path,raw_path`; estado: `http_status,status_code,http_code,success`. Se exige estado exitoso explícito (200 o equivalente documentado), ruta local bajo la raíz y exactamente una fila por ID. Si M2 mantiene historial de intentos, preparar una vista final por ID antes de M6. |
| `data/processed/books_classical.csv` | `doc_id,title,category,description`. Título y categoría obligatorios; descripción vacía cuando no existe según el diccionario. Una fila por ID. |
| `data/processed/sample_ids.csv` | `doc_id` (puede incluir `source_url`). Muestra fija de 50 IDs distintos del catálogo, acordada antes de ajustar el extractor LLM o examinar rankings. |
| `data/processed/validated_enrichment.jsonl` | Una línea por registro aprobado por M5: `{"doc_id":"…","validated":true,"enrichment":{"summary":"…","keywords":["…"],"topics":["…"]}}`. Cada valor en `enrichment` debe ser texto, lista de textos o null. El archivo contiene únicamente campos de enriquecimiento aprobados, no datos de evidencia, metadatos, ni salidas sin revisar. |

La entrada M4 sin validez humana no se admite en C. Un registro con
`validated:false`, referencia a un ID fuera de muestra, duplicado o tipos
incorrectos es un error, no una oportunidad para corregir los datos
silenciosamente.

A y B deben cubrir exactamente el universo de `urls.csv`. El informe de M1
es la fuente para demostrar que el catálogo está completo; una coincidencia
de IDs en M6 por sí sola no demuestra que el crawler encontró todos los libros.

## Muestreo y ejecución

Antes de empezar M4, generar la muestra determinista una sola vez:

~~~powershell
python -m src.corpus sample --seed 2027
~~~

Se ordena el universo por SHA-256 de `seed + NUL + doc_id` y se eligen los
primeros 50. Se guardan en orden lexicográfico de ID para reproducibilidad.
Una muestra existente distinta provoca un error: no se cambia silenciosamente.
No es una muestra estratificada; su selección y el seed deben quedar acordados.

Cuando estén disponibles las entradas finales (rutas relativas a la raíz del
repositorio):

~~~powershell
python -m src.corpus build
~~~

`python -m src.corpus --help` documenta opciones; `build --help` permite
cambiar rutas explícitamente. `--sample-size` y `sample --size` son para
experimentos controlados con fixtures; la entrega final usa 50.

Por defecto, se exige enriquecimiento aprobado para todos los IDs de muestra.
Si el equipo confirma que un enriquecimiento fue rechazado, puede activar
`--allow-unenriched`: C preserva B para esos IDs sin inventar texto ni
eliminarlos, y el reporte enumera los IDs sin enriquecimiento. No confundir
esa ejecución con cobertura íntegra del enriquecimiento.

## Salidas

JSONL UTF-8 en `data/processed/corpora/`, con una fila por documento en orden
lexicográfico de `doc_id`. Estructura común:

~~~json
{"doc_id":"identificador","source_url":"https://books.toscrape.com/…","text":"contenido indexable"}
~~~

| Salida | Texto y universo |
|---|---|
| `corpus_A.jsonl` | Texto visible de la ficha HTML de M2, todo el catálogo. |
| `corpus_B.jsonl` | Título, categoría y descripción de M3, todo el catálogo. |
| `corpus_A50.jsonl` | Proyección de A sobre los 50 IDs congelados. |
| `corpus_B50.jsonl` | Proyección de B sobre los mismos 50 IDs. |
| `corpus_C50.jsonl` | Texto de B50 más enriquecimiento de M5. |
| `m6_corpus_report.json` | Conteos, SHA-256 de cada salida, digest de los IDs del catálogo/muestra e IDs sin enriquecimiento si se permite continuidad. |

A usa extracción estática del texto HTML: excluye `head`, scripts, estilos,
comentarios, templates, noscript y contenido explícitamente oculto por el
atributo `hidden` o estilo inline `display:none`/`visibility:hidden`. Se
conserva la navegación visible del sitio, porque A es la línea base de texto
sin estructura. No ejecuta JS ni calcula estilos externos: no equivale a
observar todos los píxeles de un navegador. B concatena únicamente los tres
campos acordados; C no introduce nombres de claves como términos de búsqueda,
solo sus valores de texto en orden determinista.

Todas las entradas se validan antes de escribir archivos. No se sobrescriben
salidas distintas por defecto; `--overwrite` lo hace explícito. Si la
escritura falla, los archivos individuales se publican mediante reemplazo
atómico; revisar el reporte y volver a ejecutar antes de indexar.

## Criterios de aceptación

1. A y B usan exactamente los IDs descubiertos, sin duplicados ni pérdidas.
2. A50, B50 y C50 comparten exactamente los IDs de la muestra en igual orden.
3. En A no aparecen scripts, CSS ni otras secciones no visibles del HTML local.
4. B no concatena precio, rating u otros metadatos ajenos a los tres campos.
5. C conserva B sin modificación y añade solo texto aprobado por M5.
6. Fallo explícito sin salidas nuevas en caso de archivo faltante, ruta externa,
   esquema inválido, duplicado, ID inesperado, entrega parcial, error M2 o
   enriquecimiento no válido.
7. Mismos datos, seed y opciones reproducen salidas byte a byte.

## Pruebas y uso de IA

~~~powershell
python -B -m unittest discover -s tests -p test_corpus_m6.py -v
~~~

También son compatibles con pytest. Los fixtures son sintéticos, sirven para
probar los contratos y no constituyen resultados sobre los 1.000 libros. Las
pruebas no requieren red ni imágenes. Revisar el reporte real cuando M2–M5
entreguen sus datos y documentar la verificación independiente de Jhonn.

Se utilizó IA para proponer la especificación, implementación y casos límite
de prueba. Los campos y los contratos del equipo provienen de la guía y
diccionario del repositorio. Se deja explícitamente pendiente comprobar las
interfaces definitivas y los requisitos del notebook original.

## Muestra candidata para revisión

Se adjunta `data/templates/m6_sample_ids_proposed.csv`: 50 IDs obtenidos reproduciblemente con seed 2027, desde 1.000 URLs únicas del PR #2 (commit `a48bf1cb9481e8a48ae90edee5513aa9ef4881ca`). SHA-256 de urls.csv: `1562971ceacaf684511e7a56020826929302b2703e2eda256209886ad5b6eced`; SHA-256 del CSV propuesto: `32746b5c7ed44ed07ee8c715b1f8703bc3ca7e502a3aab91c3fd8571c5434d6b`. Esta es una propuesta, no la muestra humana aprobada. Confirmar con M1/M4 antes de iniciar las extracciones; ejecutar el comando de muestreo sobre urls.csv definitivo y comprobar que coincide. No se han generado anotaciones humanas ni datos experimentales.
