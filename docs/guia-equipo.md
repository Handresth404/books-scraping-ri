# Guía del equipo — Web Scrapping y Recuperación de Información

## Contexto

El notebook del profesor, 05_web_scrapping.ipynb, define el proyecto.
Trabajamos en Python con Books to Scrape. Debemos descubrir hasta 1.000
fichas, conservar HTML originales, comparar extracción clásica y LLM en
una muestra fija de 50 libros y evaluar búsquedas sobre corpus comparables.
La distribución siguiente adapta la guía de parejas a tres integrantes.
Documentar y confirmar esta adaptación con el profesor.

## Responsabilidades y revisiones

| Módulo | Desarrollo | Revisión |
|---|---|---|
| M1 Crawler | Christian Ayala | Jhonn Saeteros |
| M2 Downloader | Jhonn Saeteros | Francis Bravo |
| M3 Extractor clásico | Christian Ayala | Francis Bravo |
| M4 Extractor LLM | Jhonn Saeteros | Christian Ayala |
| M5 Validación | Francis Bravo | Christian Ayala |
| M6 Construcción del corpus | Francis Bravo | Jhonn Saeteros |
| M7 Motor de búsqueda | Christian Ayala | Jhonn Saeteros |
| M8 Evaluación RI | Francis Bravo | Christian Ayala |

## Actividades

- M1 descubre URLs y produce urls.csv, HTML del catálogo y reporte.
- M2 lee urls.csv, descarga las fichas originales y registra estados,
  fecha UTC, ruta, tamaño, SHA-256 y errores en crawl_log.csv. Debe poder
  reanudarse y respetar pausas y Retry-After.
- M3 extrae los campos del contrato del profesor desde HTML local.
  Produce books_classical.csv para las fichas adquiridas.
- M4 usa un LLM sobre los mismos 50 HTML de la muestra. Produce
  books_llm.csv, llm_evidence.jsonl y books_enriched.jsonl. Separar los
  datos literales de las inferencias y validar evidencias y tipos.
- M5 compara ambos extractores con anotaciones humanas. Mide exactitud,
  omisiones, errores, invenciones y latencia. Prueba robustez con 10 copias
  de HTML modificadas que preserven los hechos.
- M6 construye A con texto visible, B con título, categoría y descripción
  de M3, y C con B más enriquecimiento validado. A y B cubren el catálogo;
  A50, B50 y C50 usan exactamente los mismos IDs.
- M7 implementa BM25 y Dense Retrieval sobre los tres corpus de 50.
  También evalúa BM25 sobre A y B completos. Exporta rankings top 10.
- M8 prepara al menos cinco consultas en inglés y juicios de relevancia
  0, 1 o 2. Calcula Precision@5 y NDCG@10 por consulta y media macro.

## Flujo GitHub Flow y Spec-Driven Development

1. Acordar la especificación y las interfaces en docs/specifications/.
2. Crear un Issue asignado al desarrollador.
3. Crear una rama temporal desde main actualizado.
4. Implementar, probar y documentar. Hacer commits descriptivos y push.
5. Abrir un PR hacia main vinculado al Issue. Puede empezar en borrador.
6. El revisor asignado comprueba la especificación, ejecuta las pruebas
   y aporta casos independientes. Registrar evidencias y observaciones.
7. Corregir en la misma rama. Marcar Ready for review cuando esté listo.
8. Integrar después de aprobación y pruebas satisfactorias. Eliminar la
   rama y actualizar main local. No autoaprobar PR.

Usar docs/review_log.md para registrar Issue, PR, revisión y pruebas.
Se requieren al menos ocho PR de implementación revisados y ocho suites
de pruebas. El PR de configuración es adicional.

## Interfaces y orden

M1 y M2 acuerdan urls.csv con doc_id, source_url, catalogue_url y
discovered_at. El doc_id es SHA-256 de la URL normalizada. M2 conserva
ese ID. Confirmar el contrato entre Christian y Jhonn.

M1 y M2 pueden avanzar con datos locales simulados. M3 y M4 trabajan
sobre HTML de M2. M5 y M6 consumen las extracciones. M7 consume corpus
y M8 evalúa rankings. Acordar interfaces antes de desarrollar dependencias.

Seleccionar una muestra reproducible de 50 IDs antes de ajustar el LLM.
Los tres colaboran en anotaciones humanas y revisión cruzada. Fijar las
consultas y juicios de relevancia antes de examinar rankings. Documentar
la distribución de anotaciones adaptada al equipo de tres.

## Reglas comunes

Trabajar solo con Books to Scrape, respetar las indicaciones del sitio
y coordinar las solicitudes. Mantener al menos un segundo entre solicitudes
al mismo host y aplicar límites más restrictivos cuando correspondan.
No descargar imágenes. Reutilizar HTML locales para experimentos.
Las pruebas automáticas usan fixtures y mocks. No inventar resultados.
Registrar prompts, decisiones y verificaciones humanas del uso de IA.
La entrega final incluye notebook ejecutable, métricas, gráficos,
conclusiones, documentación y evidencias de revisión.

## Contexto para las IA

Cada integrante puede copiar este mensaje junto con el notebook del profesor
y la especificación de su módulo.

~~~text
Estamos desarrollando un proyecto académico de recuperación de información
en Python. Lee el notebook 05_web_scrapping.ipynb, docs/guia-equipo.md
y la especificación de mi módulo.

Mi nombre es [NOMBRE]. Mi módulo es [MÓDULO]. Mi revisor es [REVISOR].
Usamos GitHub Flow y Spec-Driven Development. Ayúdame a definir entradas,
salidas, criterios de aceptación y pruebas antes de implementar.
Respeta las interfaces acordadas y evita modificar módulos ajenos.
Explica el código para que pueda defenderlo en clase. Ejecuta las pruebas
disponibles y registra resultados reales. Ayúdame a preparar el PR y
documentar las verificaciones y el uso de IA.
~~~
