"""M1: descubrimiento reproducible de fichas de Books to Scrape."""

import argparse
import csv
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

INICIO = "https://books.toscrape.com/"
AGENTE = "BooksScrapingRI"
CAMPOS = ("doc_id", "source_url", "catalogue_url", "discovered_at")


def normalizar_url(url: str) -> str:
    """Conserva ruta y consulta, elimina fragmento y normaliza origen."""
    partes = urlsplit(url.strip())
    if partes.scheme.lower() not in ("http", "https") or not partes.hostname:
        raise ValueError("La URL debe ser absoluta y usar HTTP o HTTPS")
    if partes.username is not None or partes.password is not None:
        raise ValueError("La URL no debe incluir credenciales")
    return urlunsplit((
        partes.scheme.lower(), partes.netloc.lower(), partes.path,
        partes.query, "",
    ))


def generar_doc_id(url: str) -> str:
    return hashlib.sha256(normalizar_url(url).encode("utf-8")).hexdigest()


def extraer_enlaces_catalogo(html: str, pagina_url: str) -> tuple[list[str], str | None]:
    soup = BeautifulSoup(html, "html.parser")
    libros = [
        urljoin(pagina_url, enlace["href"])
        for enlace in soup.select("article.product_pod h3 a[href]")
    ]
    siguiente = soup.select_one("li.next a[href]")
    return libros, urljoin(pagina_url, siguiente["href"]) if siguiente else None


class CargadorHTML:
    """Solicitudes secuenciales. Se detiene ante errores o limitaciones."""

    def __init__(self, directorio: Path | None = None, intervalo: float = 1.0):
        self.directorio = Path(directorio) if directorio is not None else None
        self.intervalo = max(1.0, intervalo)
        self.ultima_solicitud = None
        self.archivos: dict[str, str] = {}
        self.reglas_robots: RobotFileParser | None = None

    def obtener(self, url: str, *, html: bool = True) -> bytes:
        if self.ultima_solicitud is not None:
            espera = self.intervalo - (monotonic() - self.ultima_solicitud)
            if espera > 0:
                sleep(espera)
        try:
            respuesta = requests.get(
                url, timeout=20, allow_redirects=False,
                headers={"User-Agent": AGENTE},
            )
            if respuesta.status_code in (429, 503):
                espera = respuesta.headers.get("Retry-After", "sin indicar")
                raise RuntimeError(
                    f"HTTP {respuesta.status_code}; detener y revisar Retry-After ({espera})"
                )
            respuesta.raise_for_status()
            if not 200 <= respuesta.status_code < 300:
                raise RuntimeError(f"HTTP inesperado: {respuesta.status_code}")
            tipo = respuesta.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if html and tipo not in ("text/html", "application/xhtml+xml"):
                raise ValueError(f"Contenido no HTML: {tipo or 'sin tipo'}")
            return respuesta.content
        finally:
            self.ultima_solicitud = monotonic()

    def __call__(self, url: str) -> str:
        if self.reglas_robots and not self.reglas_robots.can_fetch(AGENTE, url):
            raise RuntimeError(f"robots.txt no permite acceder a {url}")
        contenido = self.obtener(url)
        texto = contenido.decode("utf-8")
        if self.directorio is not None:
            self.directorio.mkdir(parents=True, exist_ok=True)
            archivo = self.directorio / f"{generar_doc_id(url)}.html"
            archivo.write_bytes(contenido)
            self.archivos[url] = str(archivo)
        return texto


def comprobar_robots(cargador: CargadorHTML) -> None:
    """Consulta las reglas antes de una ejecución en línea."""
    url = urljoin(INICIO, "robots.txt")
    try:
        contenido = cargador.obtener(url, html=False)
    except requests.HTTPError as error:
        if error.response is not None and error.response.status_code in (404, 410):
            return
        raise
    reglas = RobotFileParser(url)
    reglas.parse(contenido.decode("utf-8", errors="replace").splitlines())
    if not reglas.can_fetch(AGENTE, INICIO):
        raise RuntimeError("robots.txt no permite acceder al catálogo")
    demora = reglas.crawl_delay(AGENTE)
    tasa = reglas.request_rate(AGENTE)
    if demora:
        cargador.intervalo = max(cargador.intervalo, demora)
    if tasa and tasa.requests > 0:
        cargador.intervalo = max(cargador.intervalo, tasa.seconds / tasa.requests)
    cargador.reglas_robots = reglas


@dataclass
class ResultadoCrawler:
    libros: list[dict] = field(default_factory=list)
    paginas_visitadas: list[str] = field(default_factory=list)
    duplicados: int = 0
    enlaces_descartados: int = 0
    errores: list[dict] = field(default_factory=list)
    completo: bool = False


def _mismo_origen(url: str, origen: str) -> bool:
    partes = urlsplit(url)
    base = urlsplit(origen)
    return (partes.scheme, partes.netloc) == (base.scheme, base.netloc)


def _pagina_catalogo(url: str) -> bool:
    ruta = urlsplit(url).path
    return ruta in ("", "/", "/index.html", "/catalogue/index.html") or bool(
        re.fullmatch(r"/catalogue/page-\d+\.html", ruta)
    )


def _ficha_libro(url: str) -> bool:
    return bool(re.fullmatch(r"/catalogue/[^/]+/index\.html", urlsplit(url).path))


def rastrear_catalogo(inicio: str, cargar_html) -> ResultadoCrawler:
    resultado = ResultadoCrawler()
    pagina = normalizar_url(inicio)
    inicio = pagina
    if not _pagina_catalogo(pagina):
        raise ValueError("La URL inicial no corresponde al catálogo")
    visitadas: set[str] = set()
    libros: dict[str, dict] = {}
    while pagina:
        if pagina in visitadas:
            resultado.errores.append({"url": pagina, "error": "Ciclo de paginación"})
            break
        visitadas.add(pagina)
        try:
            html = cargar_html(pagina)
            resultado.paginas_visitadas.append(pagina)
            enlaces, siguiente = extraer_enlaces_catalogo(html, pagina)
            if not enlaces:
                raise ValueError("Página sin enlaces de libros; revisar el HTML")
        except (requests.RequestException, OSError, ValueError, RuntimeError) as error:
            resultado.errores.append({"url": pagina, "error": str(error)})
            break
        enlaces_validos = 0
        for enlace in enlaces:
            try:
                url = normalizar_url(enlace)
                valido = _mismo_origen(url, inicio) and _ficha_libro(url)
            except ValueError:
                valido = False
            if not valido:
                resultado.enlaces_descartados += 1
                continue
            enlaces_validos += 1
            if url in libros:
                resultado.duplicados += 1
                continue
            libros[url] = {
                "doc_id": generar_doc_id(url),
                "source_url": url,
                "catalogue_url": pagina,
                "discovered_at": datetime.now(timezone.utc).isoformat(),
            }
        if not enlaces_validos:
            resultado.errores.append({"url": pagina, "error": "Sin fichas válidas del catálogo"})
            break
        if not siguiente:
            resultado.completo = True
            break
        try:
            siguiente = normalizar_url(siguiente)
            if not _mismo_origen(siguiente, inicio) or not _pagina_catalogo(siguiente):
                raise ValueError("Paginación fuera del catálogo permitido")
            pagina = siguiente
        except ValueError as error:
            resultado.errores.append({"url": siguiente, "error": str(error)})
            break
    resultado.libros = list(libros.values())
    return resultado


def recorrer_catalogo(inicio: str, cargar_html) -> list[dict]:
    """Interfaz anterior para pruebas y consumidores que solo necesitan filas."""
    resultado = rastrear_catalogo(inicio, cargar_html)
    if not resultado.completo:
        raise RuntimeError(f"Recorrido incompleto: {resultado.errores}")
    return resultado.libros


def guardar_resultados(
    resultado: ResultadoCrawler, salida: Path, archivos: dict, esperados: int = 1000
) -> None:
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    # Un recorrido parcial se guarda con otro nombre para no sustituir un CSV completo.
    nombre = "urls.csv" if resultado.completo else "urls.partial.csv"
    with (salida / nombre).open("w", encoding="utf-8", newline="") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=CAMPOS)
        escritor.writeheader()
        escritor.writerows(resultado.libros)
    informe = {
        "completo": resultado.completo,
        "paginas_visitadas": len(resultado.paginas_visitadas),
        "urls_unicas": len(resultado.libros),
        "fichas_esperadas": esperados,
        "cobertura_descubrimiento": len(resultado.libros) / esperados if esperados > 0 else None,
        "duplicados": resultado.duplicados,
        "enlaces_descartados": resultado.enlaces_descartados,
        "errores": resultado.errores,
        "archivos_catalogo": archivos,
        "detalle_paginas": resultado.paginas_visitadas,
        "csv": nombre,
    }
    informe_nombre = "crawler_report.json" if resultado.completo else "crawler_report.partial.json"
    (salida / informe_nombre).write_text(
        json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--salida", type=Path, default=Path("data/processed"))
    parser.add_argument("--html", type=Path, default=Path("data/raw/catalogue"))
    parser.add_argument("--intervalo", type=float, default=1.0)
    parser.add_argument("--esperados", type=int, default=1000)
    args = parser.parse_args()
    if args.esperados <= 0 or args.intervalo < 1:
        parser.error("--esperados debe ser positivo y --intervalo debe ser al menos 1")
    cargador = CargadorHTML(args.html, args.intervalo)
    try:
        comprobar_robots(cargador)
    except (requests.RequestException, OSError, ValueError, RuntimeError) as error:
        print(f"No se inició el catálogo: {error}")
        return 1
    resultado = rastrear_catalogo(INICIO, cargador)
    guardar_resultados(resultado, args.salida, cargador.archivos, args.esperados)
    print(
        f"Páginas: {len(resultado.paginas_visitadas)} | "
        f"URLs únicas: {len(resultado.libros)} | Errores: {len(resultado.errores)}"
    )
    return 0 if resultado.completo else 1


if __name__ == "__main__":
    raise SystemExit(main())
