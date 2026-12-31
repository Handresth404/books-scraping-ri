# Arquitectura del proyecto

## Objetivo

Recopilar libros de Books to Scrape, extraer sus datos y evaluar

su impacto en la recuperación de información.

## Módulos

| Módulo | Función | Responsable |
|---|---|---|
| M1 | Crawler | Christian Ayala |
| M2 | Downloader | Jhonn Saeteros |
| M3 | Extractor clásico | Christian Ayala |
| M4 | Extractor LLM | Jhonn Saeteros |
| M5 | Validación | Francis Bravo |
| M6 | Construcción del corpus | Francis Bravo |
| M7 | Motor de búsqueda | Christian Ayala |
| M8 | Evaluación RI | Francis Bravo |

## Flujo de procesamiento

M1 → M2 → M3/M4 → M5/M6 → M7 → M8

## Fuente de datos

https://books.toscrape.com/

## Metodología

GitHub Flow y Spec-Driven Development.
