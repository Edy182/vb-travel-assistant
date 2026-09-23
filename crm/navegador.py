"""Leer una página que arma su contenido con JavaScript.

Cuándo se usa. Primero se intenta leer la liga de la forma barata, sin
navegador. Muchos portales arman la cotización en el navegador del cliente,
así que lo que llega por esa vía son las plantillas vacías — pasa con las
cotizaciones de HotelDO, que son públicas pero se rellenan al momento. Solo
en ese caso se levanta Chromium, se espera a que la página termine de
cargar, y se lee el texto ya renderizado.

Esto NO es revivir los scrapers, aunque use la misma herramienta. Un scraper
pelea con logins, sesiones que caducan y protección anti-bots. Aquí se abre
una página pública con su token en la URL y se lee. No hay credenciales, no
hay sesión que mantener, no hay formulario que llenar.

Chromium ya viene en la imagen de Docker del backend —es la imagen oficial
de Playwright— así que esto no agrega infraestructura, solo memoria mientras
corre.
"""

import ipaddress
import os
import socket
import threading
from urllib.parse import urlparse

TIEMPO_MAXIMO_MS = int(os.getenv("NAVEGADOR_TIMEOUT_MS", "25000"))
MAX_CARACTERES = 60_000

# Chromium pesa unos 300 MB mientras vive. En el contenedor del backend, que
# también atiende WhatsApp y el panel, abrir varios a la vez es la forma
# rápida de quedarse sin memoria. Se permite uno.
_turno = threading.Semaphore(1)


class NoSePudoLeer(Exception):
    pass


def _es_publica(url):
    """Rechaza lo que no sea una página pública de internet.

    La URL viene de un mensaje de WhatsApp, así que hay que tratarla como
    entrada de afuera: sin esto, alguien podría mandar una dirección de la
    red interna de Railway y usar nuestro navegador para mirar adentro.
    """
    try:
        u = urlparse(url)
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    try:
        for familia, _, _, _, direccion in socket.getaddrinfo(u.hostname, None):
            ip = ipaddress.ip_address(direccion[0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
    except (socket.gaierror, ValueError):
        return False
    return True


def leer_pagina(url):
    """Devuelve el texto visible de la página ya renderizada."""
    if not _es_publica(url):
        raise NoSePudoLeer("esa dirección no es una página pública")

    if not _turno.acquire(timeout=30):
        raise NoSePudoLeer("el navegador está ocupado, intenta en un momento")
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            navegador = p.chromium.launch(
                args=["--no-sandbox", "--disable-dev-shm-usage"]
            )
            try:
                pagina = navegador.new_page(
                    viewport={"width": 1280, "height": 1600},
                    locale="es-MX",
                )
                pagina.set_default_timeout(TIEMPO_MAXIMO_MS)
                pagina.goto(url, wait_until="domcontentloaded",
                            timeout=TIEMPO_MAXIMO_MS)
                # `networkidle` es lo que espera a que el JavaScript termine de
                # pedir sus datos. Si nunca se calla —hay páginas que sondean
                # el servidor cada pocos segundos— se sigue de largo y se lee
                # lo que haya, que suele bastar.
                try:
                    pagina.wait_for_load_state("networkidle",
                                               timeout=TIEMPO_MAXIMO_MS)
                except Exception:
                    pass
                texto = pagina.inner_text("body")
            finally:
                navegador.close()
    except NoSePudoLeer:
        raise
    except Exception as e:
        raise NoSePudoLeer(f"no se pudo abrir la página: {e}") from e
    finally:
        _turno.release()

    texto = (texto or "").strip()
    if not texto:
        raise NoSePudoLeer("la página cargó vacía")
    return texto[:MAX_CARACTERES]
