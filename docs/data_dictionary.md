# Diccionario de datos

## Campos de los libros

| Campo | Tipo | Descripción |
|---|---|---|
| doc_id | str | Identificador estable del documento |
| book_id | str | UPC del libro |
| title | str | Título |
| category | str | Categoría |
| description | str o null | Descripción |
| price | decimal | Precio con impuestos |
| currency | str | Moneda |
| rating | int o null | Valoración de 1 a 5 |
| available_stock | int o null | Unidades disponibles |
| number_of_reviews | int | Número de reseñas |
| image_url | str | URL absoluta de la portada |
| source_url | str | URL de la ficha |
| scraped_at | datetime | Fecha UTC de extracción |

Los valores ausentes se representan como nulos.
