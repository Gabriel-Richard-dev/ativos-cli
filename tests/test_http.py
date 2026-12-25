import http.client
import urllib.request

import pytest

from ativos_cli.errors import FetchError
from ativos_cli.scraper import http as http_module
from ativos_cli.scraper.http import Http

B3 = "https://sistemaswebb3-listados.b3.com.br/x"


@pytest.fixture
def calls(monkeypatch):
    monkeypatch.setattr(http_module.time, "sleep", lambda seconds: None)
    timeouts = []

    def install(error):
        def urlopen(request, timeout):
            timeouts.append(timeout)
            raise error

        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
        return timeouts

    return install


def test_b3_gives_up_sooner_and_retries_more(calls):
    timeouts = calls(TimeoutError("timed out"))
    with pytest.raises(FetchError, match="Tempo esgotado"):
        Http().get(B3)
    assert timeouts == [10] * 4


def test_other_sites_keep_default(calls):
    timeouts = calls(TimeoutError("timed out"))
    with pytest.raises(FetchError):
        Http().get("https://dados.cvm.gov.br/x")
    assert timeouts == [20] * 3


def test_truncated_answer_is_a_network_error(calls):
    calls(http.client.IncompleteRead(b""))
    with pytest.raises(FetchError, match="Falha de conex"):
        Http().get(B3)
