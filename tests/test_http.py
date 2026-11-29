"""Tests for the HTTP layer."""

from __future__ import annotations

import ssl

import pytest

from cyii.http import CERT_PATH, build_ssl_context, fetch

PORTAL_HOME = "https://oficinavirtual.canaldeisabelsegunda.es/"
INTERMEDIATE_CN = "Sectigo Public Server Authentication CA OV R36"


def _common_names(context: ssl.SSLContext) -> set:
    names = set()
    for cert in context.get_ca_certs():
        for attribute in cert.get("subject", ()):
            for key, value in attribute:
                if key == "commonName":
                    names.add(value)
    return names


def test_ssl_context_loads_intermediate():
    assert CERT_PATH.is_file(), f"bundled intermediate not found at {CERT_PATH}"

    context = build_ssl_context()

    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert INTERMEDIATE_CN in _common_names(context)


@pytest.mark.live
def test_fetch_homepage_live():
    response = fetch(PORTAL_HOME)

    assert response.status == 200
