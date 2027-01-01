"""Pruebas independientes de M1. Ninguna realiza solicitudes reales."""

import csv
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

import src.crawler as crawler

BASE = "https://books.toscrape.com/"


def pagina(enlaces, siguiente=None):
    libros = "".join(
        f'<article class="product_pod"><h3><a href="{url}">Libro</a></h3></article>'
        for url in enlaces
    )
    proxima = f'<li class="next"><a href="{siguiente}">Next</a></li>' if siguiente else ""
    return libros + proxima


def respuesta(estado=200, contenido=b"<html>ok</html>", tipo="text/html"):
    r = Mock(status_code=estado, content=contenido, headers={"Content-Type": tipo})
    if estado >= 400:
        r.raise_for_status.side_effect = requests.HTTPError(f"HTTP {estado}", response=r)
    return r


def test_recorrido_completo_y_campos():
    segunda = BASE + "catalogue/page-2.html"
    paginas = {
        BASE: pagina(["catalogue/a/index.html"], "catalogue/page-2.html"),
        segunda: pagina(["a/index.html", "b/index.html"]),
    }
    resultado = crawler.rastrear_catalogo(BASE, paginas.__getitem__)
    assert resultado.completo
    assert resultado.paginas_visitadas == [BASE, segunda]
    assert len(resultado.libros) == 2
    assert resultado.duplicados == 1
    assert tuple(resultado.libros[0]) == crawler.CAMPOS
    assert resultado.libros[0]["doc_id"] == crawler.generar_doc_id(BASE + "catalogue/a/index.html")
    assert resultado.libros[0]["discovered_at"].endswith("+00:00")


def test_descarta_enlaces_ajenos_y_no_fichas():
    html = pagina(["https://example.org/catalogue/a/index.html", "/category/a.html"])
    resultado = crawler.rastrear_catalogo(BASE, lambda _: html)
    assert resultado.libros == []
    assert resultado.enlaces_descartados == 2
    assert not resultado.completo


def test_paginacion_fuera_de_alcance():
    resultado = crawler.rastrear_catalogo(
        BASE, lambda _: pagina(["catalogue/a/index.html"], "https://example.org/page.html")
    )
    assert not resultado.completo
    assert len(resultado.errores) == 1


def test_pagina_sin_libros_no_se_declara_completa():
    resultado = crawler.rastrear_catalogo(BASE, lambda _: "<html>Error</html>")
    assert not resultado.completo
    assert "sin enlaces" in resultado.errores[0]["error"]


def test_error_conserva_resultado_parcial(tmp_path):
    segunda = BASE + "catalogue/page-2.html"

    def cargar(url):
        if url == segunda:
            raise requests.Timeout("Tiempo agotado")
        return pagina(["catalogue/a/index.html"], segunda)

    resultado = crawler.rastrear_catalogo(BASE, cargar)
    assert not resultado.completo
    assert len(resultado.libros) == 1
    assert resultado.errores[0]["url"] == segunda
    crawler.guardar_resultados(resultado, tmp_path, {})
    assert (tmp_path / "urls.partial.csv").exists()
    assert not (tmp_path / "urls.csv").exists()


def test_exportacion_csv_y_reporte(tmp_path):
    resultado = crawler.rastrear_catalogo(
        BASE, lambda _: pagina(["catalogue/a/index.html"])
    )
    crawler.guardar_resultados(resultado, tmp_path, {BASE: "catalogo.html"})
    with (tmp_path / "urls.csv").open(encoding="utf-8", newline="") as archivo:
        lector = csv.DictReader(archivo)
        assert lector.fieldnames == list(crawler.CAMPOS)
        assert len(list(lector)) == 1
    reporte = json.loads((tmp_path / "crawler_report.json").read_text(encoding="utf-8"))
    assert reporte["completo"]
    assert reporte["urls_unicas"] == 1
    assert reporte["cobertura_descubrimiento"] == 0.001


def test_fichas_del_html_real_guardado():
    ruta = Path(__file__).parent / "fixtures" / "catalogue_page_1.html"
    enlaces, siguiente = crawler.extraer_enlaces_catalogo(ruta.read_text(encoding="utf-8"), BASE)
    assert len(enlaces) == 20
    assert all(crawler._ficha_libro(url) and crawler._mismo_origen(url, BASE) for url in enlaces)
    assert crawler._pagina_catalogo(siguiente)


def test_cargador_respeta_pausa_y_guarda_bytes(monkeypatch, tmp_path):
    solicitar = Mock(return_value=respuesta(contenido=b"<html>original</html>"))
    reloj = Mock(side_effect=[10.0, 10.25, 11.0])
    esperar = Mock()
    monkeypatch.setattr(crawler.requests, "get", solicitar)
    monkeypatch.setattr(crawler, "monotonic", reloj)
    monkeypatch.setattr(crawler, "sleep", esperar)
    cargador = crawler.CargadorHTML(tmp_path)
    assert cargador(BASE) == "<html>original</html>"
    cargador(BASE + "catalogue/page-2.html")
    esperar.assert_called_once_with(0.75)
    assert solicitar.call_count == 2
    assert len(list(tmp_path.glob("*.html"))) == 2
    assert all(p.read_bytes() == b"<html>original</html>" for p in tmp_path.glob("*.html"))


@pytest.mark.parametrize("estado", [404, 429, 503])
def test_cargador_detiene_errores_http(monkeypatch, estado):
    solicitar = Mock(return_value=respuesta(estado))
    monkeypatch.setattr(crawler.requests, "get", solicitar)
    cargador = crawler.CargadorHTML()
    with pytest.raises((requests.HTTPError, RuntimeError)):
        cargador(BASE)
    assert solicitar.call_count == 1
    assert cargador.ultima_solicitud is not None


def test_contenido_no_html(monkeypatch):
    monkeypatch.setattr(crawler.requests, "get", Mock(return_value=respuesta(tipo="application/json")))
    with pytest.raises(ValueError, match="Contenido no HTML"):
        crawler.CargadorHTML()(BASE)


def test_robots_limita_paginas_y_pausa(monkeypatch):
    cargador = crawler.CargadorHTML()
    monkeypatch.setattr(
        cargador, "obtener",
        Mock(return_value=b"User-agent: *\nDisallow: /catalogue/page-2.html\nCrawl-delay: 3\n"),
    )
    crawler.comprobar_robots(cargador)
    assert cargador.intervalo == 3
    with pytest.raises(RuntimeError, match="robots.txt"):
        cargador(BASE + "catalogue/page-2.html")


def test_comando_completo_simulado(monkeypatch, tmp_path):
    respuestas = [
        respuesta(404),
        respuesta(contenido=pagina(["catalogue/a/index.html"], "catalogue/page-2.html").encode()),
        respuesta(contenido=pagina(["b/index.html"]).encode()),
    ]
    solicitar = Mock(side_effect=respuestas)
    monkeypatch.setattr(crawler.requests, "get", solicitar)
    monkeypatch.setattr(crawler, "sleep", Mock())
    monkeypatch.setattr(sys, "argv", [
        "crawler", "--salida", str(tmp_path / "processed"),
        "--html", str(tmp_path / "catalogue"), "--esperados", "2",
    ])
    assert crawler.main() == 0
    assert solicitar.call_count == 3
    assert len(list((tmp_path / "catalogue").glob("*.html"))) == 2
    reporte = json.loads((tmp_path / "processed" / "crawler_report.json").read_text(encoding="utf-8"))
    assert reporte["urls_unicas"] == 2
    assert reporte["cobertura_descubrimiento"] == 1
