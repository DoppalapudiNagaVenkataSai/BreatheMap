"""Unit tests for NominatimAdapter including Open-Meteo fallback and reverse errors."""

import httpx
import pytest
import respx

from app.core.errors import ProviderUnavailableError
from app.providers.nominatim import (
    NOMINATIM_REVERSE_URL,
    NOMINATIM_SEARCH_URL,
    OPEN_METEO_GEOCODE_URL,
    NominatimAdapter,
)


@pytest.mark.asyncio
async def test_nominatim_search_falls_back_to_open_meteo_on_http_error() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_SEARCH_URL).mock(return_value=httpx.Response(429))
        mock.get(OPEN_METEO_GEOCODE_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "name": "Connaught Place",
                            "admin1": "Delhi",
                            "country": "India",
                            "latitude": 28.6315,
                            "longitude": 77.2167,
                            "country_code": "IN",
                        }
                    ]
                },
            )
        )
        async with httpx.AsyncClient() as client:
            adapter = NominatimAdapter(client)
            results = await adapter.search("Connaught Place")

    assert len(results) == 1
    assert results[0]["label"] == "Connaught Place, Delhi, India"
    assert results[0]["country_code"] == "in"


@pytest.mark.asyncio
async def test_nominatim_fallback_raises_when_open_meteo_also_fails() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_SEARCH_URL).mock(return_value=httpx.Response(503))
        mock.get(OPEN_METEO_GEOCODE_URL).mock(return_value=httpx.Response(500))
        async with httpx.AsyncClient() as client:
            adapter = NominatimAdapter(client)
            with pytest.raises(ProviderUnavailableError):
                await adapter.search("Delhi")


@pytest.mark.asyncio
async def test_nominatim_reverse_handles_error_payload_and_http_failure() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_REVERSE_URL).mock(
            side_effect=[
                httpx.Response(200, json={"error": "Unable to geocode"}),
                httpx.Response(404),
            ]
        )
        async with httpx.AsyncClient() as client:
            adapter = NominatimAdapter(client)
            assert await adapter.reverse(0.0, 0.0) is None
            with pytest.raises(ProviderUnavailableError):
                await adapter.reverse(28.6, 77.2)
