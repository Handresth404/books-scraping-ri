import pytest

from src.crawler import normalizar_url, generar_doc_id
from src.crawler import extraer_enlaces_catalogo
from src.crawler import rastrear_catalogo

def test_normalizar_url():
    url = " HTTPS://BOOKS.TOSCRAPE.COM/catalogue/libro/index.html#detalle "

    assert normalizar_url(url) == (
        "https://books.toscrape.com/catalogue/libro/index.html"
    )


def test_doc_id_estable():
    url = "https://books.toscrape.com/catalogue/libro/index.html"

    assert generar_doc_id(url) == generar_doc_id(url)
    assert len(generar_doc_id(url)) == 64


def test_doc_id_distinto():
    url1 = "https://books.toscrape.com/catalogue/libro-1/index.html"
    url2 = "https://books.toscrape.com/catalogue/libro-2/index.html"

    assert generar_doc_id(url1) != generar_doc_id(url2)


def test_url_invalida():
    with pytest.raises(ValueError):
        normalizar_url("/catalogue/libro/index.html")

def test_extraer_enlaces_catalogo():
    html = """
    <article class="product_pod">
        <h3><a href="libro_1/index.html">Libro 1</a></h3>
    </article>
    <li class="next"><a href="page-2.html">Next</a></li>
    """

    libros, siguiente = extraer_enlaces_catalogo(
        html,
        "https://books.toscrape.com/catalogue/page-1.html"
    )

    assert libros == [
        "https://books.toscrape.com/catalogue/libro_1/index.html"
    ]
    assert siguiente == (
        "https://books.toscrape.com/catalogue/page-2.html"
    )


def test_ultima_pagina():
    html = '<article class="product_pod"></article>'

    libros, siguiente = extraer_enlaces_catalogo(
        html,
        "https://books.toscrape.com/catalogue/page-50.html"
    )

    assert libros == []
    assert siguiente is None

from pathlib import Path


def test_catalogo_real_guardado():
    archivo = Path("tests/fixtures/catalogue_page_1.html")
    html = archivo.read_text(encoding="utf-8")

    libros, siguiente = extraer_enlaces_catalogo(
        html,
        "https://books.toscrape.com/"
    )

    assert len(libros) == 20
    assert siguiente is not None
    assert all(
        url.startswith("https://books.toscrape.com/")
        for url in libros
    )

def test_recorrer_catalogo_sin_duplicados_ni_ciclos():
    pagina1 = "https://books.toscrape.com/catalogue/page-1.html"
    pagina2 = "https://books.toscrape.com/catalogue/page-2.html"

    paginas = {
        pagina1: """
            <article class="product_pod">
                <h3><a href="libro/index.html">Libro</a></h3>
            </article>
            <li class="next"><a href="page-2.html">Next</a></li>
        """,
        pagina2: """
            <article class="product_pod">
                <h3><a href="libro/index.html">Libro</a></h3>
            </article>
            <li class="next"><a href="page-1.html">Next</a></li>
        """
    }

    resultado = rastrear_catalogo(inicio=pagina1, cargar_html=paginas.__getitem__)

    assert len(resultado.libros) == 1
    assert resultado.libros[0]["source_url"].endswith("/libro/index.html")
    assert resultado.duplicados == 1
    assert not resultado.completo
    assert "Ciclo" in resultado.errores[0]["error"]
