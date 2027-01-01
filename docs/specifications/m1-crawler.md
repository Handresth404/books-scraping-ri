# M1 - Crawler



## Responsable

Christian Ayala



## Revisor

Jhonn Saeteros



## Objetivo

Recorrer el catálogo de Books to Scrape y descubrir

las URLs de las fichas individuales de los libros.



## Entrada

- URL inicial del catálogo.



## Salidas

- urls.csv

- Páginas HTML del catálogo.

- Resumen de páginas recorridas, URLs y errores.



## Campos de urls.csv

- doc\_id

- source\_url

- catalogue\_url

- discovered\_at



## Requisitos

- Recorrer la paginación hasta el final.

- Resolver enlaces relativos.

- Evitar URLs duplicadas.

- Mantener un registro de páginas visitadas.

- Generar un doc\_id estable a partir de la URL normalizada.

- Limitarse al sitio y al catálogo acordados.

- Respetar las indicaciones de acceso y coordinar las pausas.

- Registrar errores de solicitudes.



## Criterios de aceptación

- Se recorre el catálogo hasta la última página.

- No hay URLs duplicadas.

- Las URLs corresponden a fichas del sitio.

- El proceso termina si encuentra un ciclo.

- Se genera urls.csv con los campos definidos.

- Se informa la cobertura y los errores encontrados.



## Pruebas previstas

- Paginación con enlaces relativos.

- Última página sin enlace siguiente.

- URL duplicada.

- Ciclo de paginación.

- Enlace externo.

- Respuesta HTTP fallida.



Las pruebas usarán HTML local o respuestas simuladas.AS
