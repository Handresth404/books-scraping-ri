# M8 — Evaluación de recuperación de información

**Responsable:** Francis Bravo. **Revisor:** Christian Ayala.
**Estado:** propuesta de interfaz; requiere acuerdo con M6/M7 y revisión humana. Los criterios se basan en docs/guia-equipo.md y docs/data_dictionary.md; el notebook 05_web_scrapping.ipynb no se encontró en el repositorio y queda pendiente contrastarlo con el profesor. Las pruebas unitarias son sintéticas, no resultados experimentales.

## Objetivo y protocolo

Medir la efectividad de los rankings de M7 mediante Precision@5 y nDCG@10 para un conjunto fijo de al menos cinco consultas en inglés. Comparar seis ejecuciones sobre exactamente los mismos 50 IDs: BM25 y Dense Retrieval sobre A50, B50 y C50. Evaluar también BM25 sobre A y B completos cuando estén disponibles. No comparar directamente métricas de tamaños de corpus distintos como si fueran el mismo experimento.

1. Seleccionar los 50 IDs reproducibles de M6 y acordar consultas **antes de examinar rankings**. El archivo `data/templates/m8_queries_proposed.csv` es una propuesta para revisión, no una selección confirmada.
2. Usando el HTML original (no los rankings), tres integrantes anotan relevancia manualmente, conservando fecha, criterio y desacuerdos; resolver por consenso. 0 = no relevante, 1 = parcialmente relevante, 2 = altamente relevante. No usar el extractor ni un LLM como juez de referencia. Para el experimento de 50 IDs, anotar los 50 documentos para cada consulta. Para el de catálogo completo, anotar todos los documentos si es viable; en caso contrario declarar cobertura e incompletitud: las métricas condicionadas al conjunto juzgado no equivalen a relevancia del catálogo completo. No sustituir automáticamente juicios faltantes por 0.
3. Congelar los CSV de consultas, juicios e IDs de la muestra (y del catálogo completo, si se evaluará) mediante el comando `freeze` **antes de recibir o inspeccionar rankings**. Conservar el manifiesto/versiones junto al registro de revisión y evitar modificar retroactivamente los juicios. Los hashes detectan cambios de contenido o sustitución de IDs; no prueban por sí solos cuándo se examinaron rankings.
4. Evaluar los CSV de M7. El primer modo, predeterminado, exige todos los juicios para el universo de cada corrida. El modo explícito `--unjudged zero` permite evaluar con juicios incompletos, contabiliza documentos y posiciones no juzgados y etiqueta los resultados como provisionales. Comparar bajo idéntico conjunto de juicios dentro del mismo universo.

## Contrato de entrada (CSV UTF-8, encabezados exactos; columnas adicionales permitidas)

| Archivo | Columnas mínimas | Reglas |
|---|---|---|
| Consultas | query_id,query | IDs únicos, mínimo 5 textos únicos no vacíos; inglés requiere revisión humana. |
| Qrels | query_id,doc_id,relevance | Una fila por par, 0/1/2 enteros, query_id declarado; opcionales annotator,notes. No filas falsas. |
| IDs de muestra | doc_id | Exactamente 50 IDs únicos de M6. |
| IDs catálogo | doc_id | Universo A/B completo y común (urls.csv de M6); debe contener los IDs de muestra. Requerido si se evalúan A/B. |
| Rankings | method,corpus,query_id,doc_id,rank | method bm25 o dense (case-insensitive), corpus A50/B50/C50 o A/B (solo bm25). Rank entero contiguo desde 1 hasta 10. Orden de filas indiferente. doc_id único por consulta/corrida, dentro del universo correspondiente. score opcional, no afecta métricas. Para consulta válida con cero documentos emitir una fila con doc_id y rank vacíos. |
| Congelación | JSON generado por freeze | SHA-256 exacto de consultas, qrels, IDs de muestra (obligatorio) y catálogo completo (si procede), fecha UTC, política de juicios faltantes y conteos por consulta. Manifiesto v2. |

El contrato de rankings se propone para acordarlo con M7 antes de implementar su exportador. M7 debe emitir fila por cada consulta y corrida, aunque no encuentre resultados. Los CSV de ranking pueden concatenarse (un encabezado) o pasarse mediante `--rankings` varias veces. Debe haber las seis corridas de muestra; `--allow-partial` admite pruebas parciales explícitas. Si hay solo uno de A/B completo, se informa que no hay par comparable. Duplicados, saltos de rank, IDs desconocidos y consultas omitidas son errores; no se inventan resultados.

## Fórmulas

- Precision@5 = documentos con relevancia mayor que cero en posiciones 1–5 / 5. Aunque se devuelvan menos de 5, el denominador no cambia.
- DCG@10 = Σ (2^rel - 1) / log2(i + 1), posiciones desde 1.
- IDCG@10: el mismo cálculo sobre las mejores hasta 10 relevancias **del universo de la corrida** juzgadas para la consulta, no solo documentos retornados.
- nDCG@10 = DCG/IDCG; si IDCG=0, se define 0 por convención y se marca el caso sin positivos.
- Media macro: promedio aritmético de las métricas por consulta; todas las consultas declaradas pesan lo mismo.
- No se usa score de M7 para reordenar: rank ya expresa el orden, incluso cuando hay empates.

## Uso

Tras preparar y revisar los archivos manualmente (la plantilla de qrels solo contiene cabecera):

```powershell
python -m src.evaluation freeze --queries data/processed/m8_queries.csv --qrels data/processed/m8_qrels.csv --manifest data/processed/m8_freeze.json --sample-ids data/processed/sample_ids.csv --confirm-human-review
python -m src.evaluation evaluate --queries data/processed/m8_queries.csv --qrels data/processed/m8_qrels.csv --manifest data/processed/m8_freeze.json --sample-ids data/processed/sample_ids.csv --rankings data/processed/m7_rankings.csv --output data/processed/m8_metrics.json
python -m unittest discover -s tests -p test_evaluation_m8.py -v
```

Si se incluyen corridas A/B completas, añadir `--full-ids data/processed/urls.csv` tanto al congelar como al evaluar: no se puede incorporar un universo completo tras inspeccionar rankings. El modo estricto impide congelar si faltan juicios para el universo. Si se usó un subconjunto de juicios y se declara la limitación, añadir `--unjudged zero` en ambos comandos; se guardará el conteo de juicios faltantes en el manifiesto. Salida JSON: métricas y cobertura por consulta, media macro por corrida, advertencias, estado de comparación y hashes de congelación; valores sin redondear para análisis posterior. La salida no incluye gráficas: se construirán en el notebook final a partir del JSON real.

## Criterios de aceptación

- Cinco o más consultas únicas; juicios manuales 0–2 verificados y congelados antes de evaluar.
- Mismo universo A50/B50/C50 y validación de miembros, universo A/B completo separado.
- Fórmulas verificadas con casos sintéticos: ranking perfecto, ranking incorrecto, posiciones graduales, listas cortas/vacías, sin positivos, macro y filtro por universo.
- Rechazo de entradas corruptas, duplicadas, incompletas o alteradas después de congelar.
- Informe explícito si el conjunto juzgado es incompleto, sin resultados inventados.
- Ejecuciones reales pendientes de M6/M7 y de juicio humano. Revisión independiente de Christian pendiente.


## Verificación local y uso de IA

- Python 3.13: `py -3.13 -m unittest discover -s tests -p test_evaluation_m8.py -v`: 24 pruebas aprobadas con fixtures sintéticos. No se consultó M7 ni se obtuvieron métricas reales.
- IA utilizada bajo instrucción de Francis para preparar especificación, implementación y pruebas de M8 a partir de la guía de equipo. Se aceptaron las fórmulas y contratos anteriores sujetos a revisión de Christian; no se generaron qrels artificiales para evaluación real. La validación independiente, aceptación de consultas, anotación humana y contraste con el notebook siguen pendientes.
