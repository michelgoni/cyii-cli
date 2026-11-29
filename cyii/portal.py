"""Portal endpoints: contract selection and Liferay ``p_auth`` tokens."""

from __future__ import annotations

BASE_URL = "https://oficinavirtual.canaldeisabelsegunda.es"
CONSUMPTION_URL = BASE_URL + "/group/ovir/consumo"
LOGIN_PATH = "/c/portal/login"


def is_login_location(location: str) -> bool:
    """True when a redirect points at the Liferay login page."""
    return LOGIN_PATH in (location or "")
