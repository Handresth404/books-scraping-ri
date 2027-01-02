# M5 — Validación de extractores y enriquecimiento

**Desarrollador:** Francis Bravo · **Revisor:** Christian Ayala.

## 1. Alcance y dependencias

Evaluar los hechos extraídos del mismo conjunto fijo de 50 fichas por M3
(clásico) y M4 (LLM), frente a anotaciones humanas. Medir exactitud,
omisiones, errores, invenciones y latencia. Evaluar robustez sobre diez HTML
modificados sin alterar sus hechos. El módulo no descarga páginas, no llama
a un LLM, no ajusta extractores y no genera anotaciones humanas artificiales.

Esta especificación se basa en la guía del equipo
(la rama feature/crawler, docs/guia-equipo.md) y en el diccionario de
chore/project-setup. El notebook 05_web_scrapping.ipynb del profesor
no está disponible en el repositorio inspeccionado; confirmar cualquier
requisito adicional con el notebook original y acordar las interfaces con
M2/M3/M4 antes de integrar. Los resultados experimentales permanecen
pendientes hasta disponer de las extracciones y anotaciones reales.

## 2. Entradas y contratos

Todos los CSV tienen encabezado, UTF-8 (se tolera BOM de importación), un
doc_id por fila y sin IDs duplicados. El identificador se hereda de M1;
no se recalcula ni sustituye por el UPC.

| Entrada | Columnas / estructura | Origen |
|---|---|---|
| data/processed/sample_ids.csv | doc_id, source_url opcional | M6, muestra congelada antes de ajustar M4 |
| data/processed/gold_annotations.csv | doc_id, los 11 campos literales, annotated_by | equipo, anotación humana sobre HTML original |
| data/processed/books_classical.csv | doc_id y los campos literales, latency_ms opcional | M3 |
| data/processed/books_llm.csv | doc_id y los mismos campos literales, latency_ms opcional | M4 |
| CSV de latencia opcionales (uno por extractor) | doc_id, latency_ms | cronometraje real de cada ficha |
| data/processed/crawl_log.csv | doc_id, columna de ruta local de HTML | M2; nombre de columna acordado con el equipo |
| data/processed/books_enriched.jsonl | por línea: {"doc_id":"...","enrichment":{...}} | M4, estructura de intercambio propuesta con M6 |
| data/processed/llm_evidence.jsonl | evidencias originales, separadas de inferencias | M4; insumo de revisión manual |
| data/processed/enrichment_reviews.csv | doc_id, annotated_by, approved (true/false), enrichment_sha256, notes | revisión humana explícita |

Se distinguen los hechos literales documentados en el diccionario:
book_id, title, category, description, price, currency, rating,
available_stock, number_of_reviews, image_url, source_url. doc_id
es la clave del join, no un campo de exactitud; scraped_at es metadato
de ejecución y no se compara (cada extractor puede ejecutarse a distinta
hora). description, rating y available_stock admiten ausencia conforme
al diccionario; los restantes campos deben estar completos en gold.

Los nulos se escriben como celda vacía o literal "null"; cero es un valor
válido (p. ej., stock y número de reseñas). En texto se normaliza Unicode
NFC y espacios, no se toleran diferencias semánticas, de mayúsculas o
puntuación salvo el código de moneda ISO, comparado en mayúsculas.
Precio es Decimal finito no negativo; rating es entero 1–5;
stock/reseñas son enteros no negativos; URLs requieren http/https
y host. Verificar en la fuente los casos especiales de codificación.

El gold debe contener exactamente los IDs de la muestra, sin duplicados y
con firma/identificación del anotador en cada fila. La plantilla se llena
observando las fichas originales, son datos humanos, no generados por IA.
Un reparto posible de trabajo es 17/17/16 fichas con revisión cruzada;
el equipo debe registrar quién anotó/revisó y acordar las discrepancias
antes del cálculo. No confundir esta propuesta con reparto ya confirmado.

M3 puede entregar más filas que las 50; sólo se evalúa la intersección
con muestra, pero todos los IDs que no presentan salida permanecen en el
denominador. M4 debería entregar exactamente las 50; las extras se
reportan y no se evalúan. Las filas y columnas de predicción ausentes
se tratan como valores no aportados. Se informa cobertura junto con
exactitud para que fallos de extracción no se oculten.

## 3. Métricas

Cada (doc_id, campo, extractor) se clasifica una sola vez:

- correct: valor presente y coincide exactamente tras normalización.
- correct_absent: referencia y extractor indican ausencia.
- omission: referencia presente y extractor omite el valor, o no aporta fila.
- error: referencia presente y extractor aporta un valor diferente o inválido.
- invention: referencia ausente y extractor afirma tener un valor.

Esta definición cuantitativa separa una afirmación en un campo realmente
ausente de un error de valor. No prueba que un error diferente sea una
alucinación de origen LLM, ni evalúa la veracidad de afirmaciones
inferidas libres; esa revisión requiere evidencia humana.

Exactitud global = (correct + correct_absent) / total de comparaciones.
Exactitud de valores presentes = correct / esperados presentes.
Tasa de omisión = omission / esperados presentes.
Tasa de error = error / esperados presentes.
Tasa de invención = invention / esperados ausentes.
Se generan también estas métricas por campo, cobertura de documentos y
conteo de documentos totalmente correctos. Denominador cero = null
(no aplica), no 0%. Las cifras son proporciones 0–1.

Latencia real en milisegundos se lee de latency_ms por ficha,
o de un CSV externo identificado por extractor; no se sustituye por
latencia simulada. Reporta n observado, n ausente, media, mediana y p95
por rango más cercano. Acordar con M3/M4 que los cronómetros cubran la
extracción completa bajo comparable configuración, incluyendo llamada
LLM y procesamiento, excluyendo descarga del HTML. No confundir la
latencia de evaluación de M5 con la de los extractores.

## 4. Enriquecimientos válidos (contrato M6)

Las inferencias de M4 no son anotaciones literales y se mantienen aparte.
El JSONL de intercambio tiene un objeto anidado enrichment, campos
textuales o listas de textos (por ejemplo, summary, keywords, topics;
null admitido si otro campo aporta texto). No se promocionan
datos vacíos ni anidados complejos. Si M4 usa otro formato, acordar
el adaptador de entrada antes de ejecutar.

El anotador debe revisar los textos del enriquecimiento frente a la
ficha original y a las evidencias de M4. Registrar approved=true sólo
si confirma hechos, tipo y ausencia de inferencias engañosas; approved=false
si rechaza; vacío si aún no revisa. No se confía en una marca validated
del LLM. El hash SHA-256 identifica el contenido textual normalizado
revisado, de modo que una modificación obliga a revisarlo nuevamente.
La firma y aprobación son humanas; el programa verifica el contrato
y el hash, no afirma comprobar semánticamente las evidencias por sí mismo.

El resultado data/processed/validated_enrichment.jsonl contiene sólo
{"doc_id":"...","validated":true,"enrichment":{...}} con revisión válida.
Se genera un informe JSON con aprobados, rechazados y pendientes.
M6 mantiene la misma muestra en A50/B50/C50, no descarta filas en silencio.
Si faltan aprobaciones, no afirmar que C está enriquecido por completo.

## 5. Robustez

Seleccionar diez IDs de la muestra mediante orden determinista por
SHA-256 de semilla + ID (semilla predeterminada books-m5-robustness-v1).
No elegir a partir de resultados de M3/M4. La perturbación aplica
variaciones controladas de marcado HTML (atributos inertes, comentarios,
espacios dentro de etiquetas, mayúsculas HTML, reordenación de atributos
únicos y envoltura del título con span). Se conserva el contenido, las clases de rating, las URLs y
el texto visible; se comprueba automáticamente que el texto visible
normalizado y los atributos semánticos no cambien. Revisar visualmente el manifiesto/HTML si
la ficha difiere del HTML esperado.

Se guardan copias en directorio distinto del original; nunca se
sobrescribe el HTML de M2. El manifiesto incluye doc_id, original_html_path,
html_path, SHA-256 original y modificado y transformación aplicada.
Los dos extractores se ejecutan sobre esas mismas diez copias (fuera
del módulo M5), conservando los IDs y usando la misma configuración
de extracción que en las fichas originales. Los resultados se comparan
contra el mismo gold exclusivamente para esos diez IDs. El JSON
incluye métricas de ambos extractores antes/después y deltas de
exactitud modificado menos original; un CSV permite inspeccionar
transiciones campo por campo. Los cambios se limitan deliberadamente
a perturbaciones seguras de marcado: no abarcan cambio completo de
layout ni perturbación semántica, y la conclusión no se generaliza
fuera de esta muestra.

## 6. Comandos reproducibles y salidas

Ejecutar desde la raíz del repositorio con Python 3.10 o posterior.
M5 no requiere dependencias externas para ejecución; pytest se usa
para pruebas. Los nombres/rutas concretos se pueden cambiar por CLI. Las plantillas
no se sobreescriben: usar una ruta nueva para no perder revisiones humanas.
La CLI rechaza rutas de entrada/salida coincidentes.

~~~powershell
python -m src.validation annotation-template --sample data/processed/sample_ids.csv --out data/processed/gold_annotations.csv
# Completar manualmente el CSV; no usar la plantilla vacía como gold.
python -m src.validation evaluate --sample data/processed/sample_ids.csv --gold data/processed/gold_annotations.csv --classical data/processed/books_classical.csv --llm data/processed/books_llm.csv --report data/processed/m5_report.json --details data/processed/m5_details.csv

python -m src.validation enrichment-review-template --sample data/processed/sample_ids.csv --enriched data/processed/books_enriched.jsonl --out data/processed/enrichment_reviews.csv
# Revisar evidencias y ficha original antes de completar las decisiones.
python -m src.validation approve-enrichment --sample data/processed/sample_ids.csv --enriched data/processed/books_enriched.jsonl --reviews data/processed/enrichment_reviews.csv --out data/processed/validated_enrichment.jsonl --report data/processed/m5_enrichment_report.json

# html_root es la raíz bajo la cual deben resolverse las rutas del manifest.
# Reemplazar html_path por la columna de ruta que confirme M2 si difiere.
python -m src.validation perturb --sample data/processed/sample_ids.csv --manifest data/processed/crawl_log.csv --html-root . --html-path-column html_path --directory data/raw/robustness --out data/processed/robustness_manifest.csv
# M3/M4 generan books_classical_modified.csv y books_llm_modified.csv
# sobre las diez copias; no mezclar con las extracciones originales.
python -m src.validation robustness --sample data/processed/sample_ids.csv --gold data/processed/gold_annotations.csv --classical data/processed/books_classical.csv --llm data/processed/books_llm.csv --manifest data/processed/robustness_manifest.csv --classical-modified data/processed/books_classical_modified.csv --llm-modified data/processed/books_llm_modified.csv --report data/processed/m5_robustness.json --details data/processed/m5_robustness_details.csv

python -m pytest -q tests/test_validation_m5.py
~~~

Semilla y cantidad de casos de robustez son argumentos explícitos.
La CLI rechaza por defecto muestras que no tengan exactamente 50 IDs
y manifiestos de robustez que no tengan exactamente 10. Se permite
--sample-count y --count para pruebas aisladas; no sustituir la cantidad
exigida durante la evaluación académica.

## 7. Criterios de aceptación y evidencia

- CA1: comprobar identidad y tamaño de la muestra; rechazar IDs duplicados,
  referencia extra/faltante y gold sin firma. Plantilla no confundida con
  datos reales.
- CA2: clasificar exhaustivamente cada campo y comparar sobre el mismo
  denominador; calcular exactitud, omisiones, errores e invenciones;
  reflejar cobertura y no excluir fallos.
- CA3: calcular estadísticas de latencia sólo con mediciones válidas,
  marcar ausencias sin inventar.
- CA4: generar diez copias reproducibles conservando el original y
  hechos; comparar métricas base y perturbadas sobre esos mismos IDs.
- CA5: promover sólo enriquecimientos revisados y aprobados; impedir
  aprobación de contenido cambiado después de la revisión.
- CA6: suite offline ejecutable con fixtures sintéticos, sin llamadas
  de red ni credenciales; entradas reales y métricas pendientes.
- CA7: concordancia final de contratos y requisitos con los compañeros
  y el notebook del profesor; revisión de Christian en PR independiente.

## 8. Uso de IA, limitaciones y siguiente paso

Se solicitó apoyo de IA para convertir la guía del equipo en especificación,
contratos de entrada/salida, implementación Python y pruebas offline
de M5. Las pruebas son datos sintéticos, no constituyen evaluación de
los 50 libros. El código, las definiciones estadísticas, el contrato
con M6 y la invariancia de las modificaciones deben ser revisados por
Francis y Christian. No atribuir anotaciones o verificación humana
hasta que se realicen. El equipo debe completar el gold y ejecutar
M3 y M4 sobre la muestra congelada y las diez copias. Registrar
métricas reales, revisar discrepancias y documentar los resultados
finales en el notebook.
