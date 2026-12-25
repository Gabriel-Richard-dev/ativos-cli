"""Coleta dos dados de cada FII a partir das fontes oficiais.

Para cada ticker:
1. CNPJ e nome, uma única vez por fundo (fica em cache): página do fundo no
   fiis.com.br; se ela não existir (ou o site falhar), cadastro da CVM pelo ISIN e, para
   fundos que mudaram de ticker, pelo nome oficial informado pela B3; por fim, busca do
   FundosNet por esse nome. O aviso do FundosNet confirma: ele precisa trazer o ticker
   procurado.
2. Data-com, valor e pagamento: último aviso de rendimentos no FundosNet (B3), e o
   aviso de antes dele para o rendimento anterior (cotação-base no COTAHIST, como o
   atual). Avisos publicados não mudam, então cada um é lido uma vez e fica em cache;
   numa atualização com cache, sobra uma requisição (a busca) por fundo. Sem CNPJ, sem
   avisos ou com o FundosNet fora do ar, valem os proventos informados pela B3.
3. Cotação-base: fechamento da data-com no arquivo COTAHIST da B3 (cache por dia), o
   mesmo que o Status Invest mostra. Enquanto o arquivo do dia não sai (manhã
   seguinte), usa a cotação-base e o Rend. % do card de rendimento do Status Invest;
   sem o card (Chrome indisponível, site bloqueando), a cotação do momento da B3,
   marcada como provisória. O Rend. % é o valor dividido pela cotação-base, cortado
   em 4 casas (como o Status Invest).

ETFs seguem outro caminho: a lista de ETFs da B3 (cache semanal) diz quais tickers são
ETF, e os proventos em dinheiro vêm do serviço de proventos da B3 (data-com, valor e
pagamento). A cotação-base vem do COTAHIST ou, antes dele sair, da cotação do momento.
Para ETFs da Buena Vista, a agenda da gestora traz as próximas datas-com antes de o
valor ser declarado.

Os tickers são consultados em paralelo (até `config.PARALLEL_REQUESTS`); dentro de
cada ticker as etapas são sequenciais, porque cada uma depende da anterior.
"""

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from ativos_cli import config
from ativos_cli.errors import AtivosError
from ativos_cli.models import (
    AssetType,
    CatalogEntry,
    FetchResult,
    FetchStatus,
    FundData,
    FundIdentity,
)
from ativos_cli.scraper import b3, buenavista, cvm, fundosnet, statusinvest
from ativos_cli.scraper.b3 import ClosingPrices
from ativos_cli.scraper.http import Http, HttpStatusError
from ativos_cli.scraper.parser import parse_catalog, parse_fund_identity
from ativos_cli.services import ResultCallback
from ativos_cli.utils.dates import now_utc
from ativos_cli.utils.money import truncate, yield_percent

log = logging.getLogger(__name__)

YIELD_PLACES = 4
# A lista de ETFs muda pouco: baixada de novo uma vez por semana.
ETF_LIST_REFRESH_SECONDS = 7 * 24 * 3600
# A B3 às vezes responde vazio por engano; tenta de novo algumas vezes.
EMPTY_ATTEMPTS = 3
FUNDOSNET_HEADERS = {"X-Requested-With": "XMLHttpRequest"}


def local_today() -> date:
    """Hoje (os testes substituem para fixar a data)."""
    return date.today()


class JsonCache:
    """Dicionário persistido num arquivo JSON, seguro entre threads."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        try:
            self._data: dict = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._data = {}

    def get(self, key: str):
        with self._lock:
            return self._data.get(key)

    def set(self, key: str, value) -> None:
        with self._lock:
            self._data[key] = value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)


class OfficialFetcher:
    def __init__(
        self,
        cache_dir: Path,
        http: Http | None = None,
        browser: statusinvest.Browser | None = None,
    ) -> None:
        self.http = http or Http()
        # Sem navegador, a cotação-base vem só da B3.
        self.browser = browser
        self.prices = ClosingPrices(self.http, cache_dir / "cotahist")
        self.identities = JsonCache(cache_dir / "fundos.json")
        self.notices = JsonCache(cache_dir / "avisos.json")
        self.cards = JsonCache(cache_dir / "statusinvest.json")
        self.registry = cvm.Registry(self.http, cache_dir / "cvm")
        self.etf_cache = JsonCache(cache_dir / "etfs.json")
        self._etfs: dict[str, str] | None = None
        self._etfs_lock = threading.Lock()

    # --- Fetcher ---------------------------------------------------------------

    def fetch(
        self, tickers: list[str], on_result: ResultCallback | None = None
    ) -> list[FetchResult]:
        results: dict[str, FetchResult] = {}
        try:
            with ThreadPoolExecutor(max_workers=config.PARALLEL_REQUESTS) as pool:
                futures = [pool.submit(self._fetch_one, t) for t in dict.fromkeys(tickers)]
                for future in as_completed(futures):
                    result = future.result()
                    results[result.ticker] = result
                    if on_result:
                        on_result(result)
        finally:
            if self.browser:
                self.browser.close()
        return [results[t] for t in tickers]

    def fetch_catalog(self) -> list[CatalogEntry]:
        """Fundos e ETFs listados na B3, mais os nomes curtos dos FIIs no fiis.com.br.

        Uma fonte com falha não impede as outras; só levanta erro se todas falharem.
        """
        error: AtivosError | None = None
        entries: dict[str, CatalogEntry] = {}
        try:
            page = self.http.get(config.CATALOG_URL).decode("utf-8", "replace")
            entries = {e.ticker: e for e in parse_catalog(page)}
        except AtivosError as exc:
            log.debug("Lista do fiis.com.br indisponível: %s", exc)
            error = exc
        for fund_type in b3.FUND_TYPES:
            try:
                funds = self._download_fund_type(fund_type)
            except AtivosError as exc:
                log.debug("Lista de %s indisponível: %s", fund_type, exc)
                error = exc
                continue
            for ticker, name in funds.items():
                # A B3 só informa o código: "XXXX11B" do fiis.com.br é o mesmo fundo.
                if ticker not in entries and f"{ticker}B" not in entries:
                    entries[ticker] = CatalogEntry(ticker=ticker, name=name)
        try:
            etfs = self.etfs(refresh=True)
        except AtivosError as exc:
            log.debug("Lista de ETFs indisponível: %s", exc)
            error, etfs = exc, {}
        for ticker, name in etfs.items():
            entries[ticker] = CatalogEntry(ticker=ticker, name=name, asset_type=AssetType.ETF)
        if not entries:
            raise error or AtivosError("Nenhuma fonte informou a lista de fundos.")
        return sorted(entries.values(), key=lambda e: e.ticker)

    # --- ETFs ------------------------------------------------------------------

    def etfs(self, refresh: bool = False) -> dict[str, str]:
        """Tickers e nomes dos ETFs listados na B3 (cache em disco por uma semana).

        Sem a lista (B3 fora do ar e nada em cache), levanta AtivosError uma vez e, no
        resto da execução, considera que não há ETFs, para não tentar a cada ticker.
        """
        with self._etfs_lock:
            if self._etfs is not None and not refresh:
                return self._etfs
            cached = self.etf_cache.get("etfs")
            age = time.time() - (self.etf_cache.get("updated_at") or 0)
            # Uma categoria nova (ex.: ETF-CRIPTO) invalida a lista antiga na hora.
            same_types = self.etf_cache.get("types") == list(b3.ETF_TYPES)
            if cached and same_types and age < ETF_LIST_REFRESH_SECONDS and not refresh:
                self._etfs = cached
                return cached
            try:
                etfs, complete = self._download_etfs()
            except AtivosError:
                if not cached:
                    self._etfs = {}
                    raise
                etfs = cached  # lista antiga vale mais que nenhuma
            else:
                if complete:
                    self.etf_cache.set("updated_at", time.time())
                    self.etf_cache.set("types", list(b3.ETF_TYPES))
                else:
                    # Faltou uma categoria: completa com a lista antiga e, sem marcar como
                    # atualizada, baixa de novo na próxima vez.
                    etfs = (cached or {}) | etfs
                self.etf_cache.set("etfs", etfs)
            self._etfs = etfs
            return etfs

    def _download_etfs(self) -> tuple[dict[str, str], bool]:
        """ETFs de todas as categorias, e se nenhuma delas falhou."""
        etfs: dict[str, str] = {}
        error: AtivosError | None = None
        for etf_type in b3.ETF_TYPES:
            try:
                etfs |= self._download_fund_type(etf_type)
            except AtivosError as exc:
                log.debug("Lista de %s indisponível: %s", etf_type, exc)
                error = exc
        if not etfs:
            raise error or AtivosError("A B3 não informou a lista de ETFs.")
        return etfs, error is None

    def _download_fund_type(self, fund_type: str) -> dict[str, str]:
        """Tickers e nomes de uma categoria. Todas têm fundos: lista vazia é falha da B3."""
        funds: dict[str, str] = {}
        page, pages = 1, 1
        while page <= pages:
            for _ in range(EMPTY_ATTEMPTS):
                found, total = b3.parse_fund_list(self.http.get(b3.fund_list_url(fund_type, page)))
                if found:
                    break
            else:
                raise AtivosError(f"A B3 respondeu a lista de {fund_type} vazia.")
            funds |= found
            pages = total
            page += 1
        return funds

    def _distributions(self, ticker: str) -> list[b3.Distribution]:
        """Proventos da B3. Resposta em branco é tentada de novo: pode ser engano dela."""
        for _ in range(EMPTY_ATTEMPTS):
            payload = self.http.get(b3.supplement_url(ticker))
            if payload.strip():
                break
        return b3.parse_distributions(payload, ticker)

    def _is_etf(self, ticker: str) -> bool:
        try:
            return ticker in self.etfs()
        except AtivosError as exc:  # sem a lista, segue como FII
            log.debug("Lista de ETFs indisponível: %s", exc)
            return False

    def _fetch_etf(self, result: FetchResult) -> FetchResult:
        ticker = result.ticker
        result.source_url = b3.supplement_url(ticker)
        try:
            data = self._etf_data(ticker)
        except AtivosError as exc:
            result.error = str(exc)
            return result
        except Exception as exc:  # nunca derruba a coleta dos outros tickers
            log.debug("Falha inesperada em %s", ticker, exc_info=True)
            result.error = f"Falha inesperada: {exc}"
            return result
        result.data = data
        result.status = FetchStatus.OK
        return result

    def _etf_data(self, ticker: str) -> FundData:
        """Proventos da B3 e, se a gestora divulgar, as próximas datas-com previstas.

        Enquanto o mês atual não tem provento declarado na B3, a próxima data-com prevista
        vira a data-com atual, com o rendimento em aberto (None) até ser declarado, e o
        último provento da B3 vira o anterior. Declarado o do mês, ele volta a valer.
        """
        name = self.etfs().get(ticker)
        data = FundData(ticker=ticker, name=name, asset_type=AssetType.ETF)
        distributions = self._distributions(ticker)
        declared = [(d.datacom, d.valor, d.data_pagamento) for d in distributions]
        source = "proventos B3"

        today = local_today()
        month_start = today.replace(day=1)
        schedule = self._etf_schedule(ticker, name)
        latest = declared[0][0] if declared else None
        if latest is None and any(s.valor and s.datacom < month_start for s in schedule):
            # A gestora já pagou em outros meses: a lista vazia é falha da B3, não um ETF
            # sem proventos. Com o erro, a carteira mantém o último dado salvo.
            raise AtivosError("A B3 não informou os proventos agora. Tente mais tarde.")
        if latest is None or latest < month_start:
            # A agenda traz também os meses passados, que não são a próxima data-com.
            since = month_start if latest is None else latest + timedelta(days=1)
            pending = [s for s in schedule if s.datacom >= since]
            if pending:
                first = pending[0]
                declared.insert(0, (first.datacom, first.valor, first.data_pagamento))
                source = "agenda da gestora"
        data.agenda = [s.datacom for s in schedule if s.datacom >= today]

        if not declared:
            data.notes.append("Nenhum provento em dinheiro informado pela B3.")
            # Sem proventos, o que interessa é como a cota está indo no dia.
            quote = self._current_quote(ticker)
            if quote:
                data.cotacao_atual = quote.price
                data.variacao_dia = quote.change_pct
                data.data_cotacao = today
            return data
        datacom, valor, pagamento = declared[0]
        data.datacom = datacom
        data.rendimento = valor
        data.data_pagamento = pagamento
        data.source_field = source
        # Cotação-base só existe a partir da data-com, e o Rend. % só com o valor.
        if valor is not None and datacom <= today:
            self._fill_base_price(data, ticker, datacom, valor)
        if len(declared) > 1:
            previous_datacom, previous_valor, _ = declared[1]
            self._fill_previous(data, ticker, previous_datacom, previous_valor)
        return data

    def _etf_schedule(self, ticker: str, name: str | None) -> list[buenavista.Scheduled]:
        """Agenda divulgada pela gestora; sem ela (ou com falha), lista vazia."""
        if not buenavista.manages(name):
            return []
        try:
            return buenavista.parse_schedule(self.http.get(buenavista.schedule_url(ticker)), ticker)
        except AtivosError as exc:
            log.debug("Agenda da gestora indisponível para %s: %s", ticker, exc)
            return []

    # --- um ticker -------------------------------------------------------------

    def _fetch_one(self, ticker: str) -> FetchResult:
        result = FetchResult(
            ticker=ticker,
            status=FetchStatus.ERROR,
            source_url=config.fund_url(ticker),
            fetched_at=now_utc(),
        )
        if self._is_etf(ticker):
            return self._fetch_etf(result)
        identity = None
        try:
            try:
                identity = self._identity(ticker)
                result.data = self._fund_data(identity)
                failure = None
            except AtivosError as exc:
                failure = exc
            if failure or result.data.datacom is None:
                # Reserva: os proventos do fundo informados pela B3.
                name = identity.name if identity else None
                result.data = self._listed_fund_data(ticker, name) or result.data
            if result.data is None:
                raise failure
        except HttpStatusError as exc:
            if exc.status == 404 and identity is None:
                result.status = FetchStatus.NOT_FOUND
                result.error = f"Ativo {ticker} não encontrado."
            else:
                result.error = str(exc)
            return result
        except AtivosError as exc:
            result.error = str(exc)
            return result
        except Exception as exc:  # nunca derruba a coleta dos outros tickers
            log.debug("Falha inesperada em %s", ticker, exc_info=True)
            result.error = f"Falha inesperada: {exc}"
            return result

        result.status = FetchStatus.OK
        if result.data.source_field == "proventos B3":
            result.source_url = b3.supplement_url(ticker)
            return result
        result.source_url = fundosnet.search_page_url(identity.cnpj)
        if result.data.source_field:
            notice_id = int(result.data.source_field.rsplit(" ", 1)[-1])
            result.source_url = fundosnet.notice_page_url(notice_id)
        return result

    def _identity(self, ticker: str) -> FundIdentity:
        cached = self.identities.get(ticker)
        if cached:
            return FundIdentity.model_validate(cached)
        try:
            page = self.http.get(config.fund_url(ticker)).decode("utf-8", "replace")
            identity = parse_fund_identity(page, expected_ticker=ticker)
        except AtivosError as exc:  # sem a página, ou site fora do ar, bloqueando ou mudado
            log.debug("fiis.com.br sem %s: %s", ticker, exc)
            identity = self._registered_identity(ticker)
            if identity is None:
                raise
        self.identities.set(ticker, identity.model_dump())
        return identity

    def _registered_identity(self, ticker: str) -> FundIdentity | None:
        """CNPJ pelo cadastro da CVM (ISIN, depois nome na B3) ou pela busca do FundosNet."""
        name = None
        try:
            fund = self.registry.by_ticker(ticker)
            if fund is None and (name := self._listed_name(ticker)):
                fund = self.registry.by_name(name)
        except AtivosError as exc:
            log.debug("Cadastro da CVM indisponível para %s: %s", ticker, exc)
            fund = None
        if fund is not None:
            return FundIdentity(ticker=ticker, name=fund.name, cnpj=fund.cnpj)
        name = name or self._listed_name(ticker)
        return self._fundosnet_identity(ticker, name) if name else None

    def _listed_name(self, ticker: str) -> str | None:
        """Nome oficial do fundo na B3, em qualquer categoria."""
        for fund_type in b3.FUND_TYPES:
            try:
                payload = self.http.get(b3.funds_search_url(ticker, fund_type))
                name = b3.parse_fund_name(payload, ticker)
            except AtivosError as exc:
                log.debug("Busca de %s em %s falhou: %s", ticker, fund_type, exc)
                continue
            if name:
                return name
        return None

    def _fundosnet_identity(self, ticker: str, name: str) -> FundIdentity | None:
        """CNPJ lido de um aviso do próprio fundo, achado pelo nome no FundosNet.

        Cobre Fiagros (fora do cadastro de FIIs da CVM) e fundos que mudaram de nome e de
        ticker (ex.: PCIP11). Só vale um aviso que traga o ticker procurado.
        """
        try:
            fund_ids = fundosnet.parse_funds(
                self.http.get(fundosnet.funds_url(name), FUNDOSNET_HEADERS)
            )
            for fund_id in fund_ids[:3]:
                url = fundosnet.search_url(fund_id=fund_id)
                for notice in fundosnet.parse_search(self.http.get(url, FUNDOSNET_HEADERS)):
                    payload = self.http.get(fundosnet.document_url(notice.id))
                    if fundosnet.parse_notice(payload, ticker, notice.id) is None:
                        continue
                    if cnpj := fundosnet.parse_notice_cnpj(payload):
                        return FundIdentity(ticker=ticker, name=name, cnpj=cnpj)
        except AtivosError as exc:
            log.debug("Busca de %s no FundosNet falhou: %s", ticker, exc)
        return None

    def _listed_fund_data(self, ticker: str, name: str | None) -> FundData | None:
        """Rendimentos do fundo pelos proventos da B3, ou None se ela não tiver nenhum."""
        if not self._etfs:  # sem a lista de ETFs, o ticker pode ser um: não arrisca o tipo
            return None
        try:
            distributions = self._distributions(ticker)
            if not distributions:
                return None
            data = FundData(ticker=ticker, name=name or self._listed_name(ticker))
            current = distributions[0]
            data.datacom = current.datacom
            data.rendimento = current.valor
            data.data_pagamento = current.data_pagamento
            data.source_field = "proventos B3"
            self._fill_base_price(data, ticker, current.datacom, current.valor, status_invest=True)
        except AtivosError as exc:
            log.debug("Proventos da B3 indisponíveis para %s: %s", ticker, exc)
            return None
        if len(distributions) > 1:
            self._fill_previous(data, ticker, distributions[1].datacom, distributions[1].valor)
        return data

    def _fund_data(self, identity: FundIdentity) -> FundData:
        data = FundData(ticker=identity.ticker, name=identity.name)
        dividend, previous = self._latest_dividends(identity)
        if dividend is None:
            data.notes.append("Nenhum aviso de rendimentos encontrado no FundosNet.")
            return data
        if previous is not None:
            self._fill_previous(data, identity.ticker, previous.datacom, previous.valor)
        data.datacom = dividend.datacom
        data.rendimento = dividend.valor
        data.data_pagamento = dividend.data_pagamento
        data.source_field = f"aviso {dividend.notice_id}"
        self._fill_base_price(
            data, identity.ticker, dividend.datacom, dividend.valor, status_invest=True
        )
        return data

    def _fill_base_price(
        self,
        data: FundData,
        ticker: str,
        datacom: date,
        valor: Decimal,
        status_invest: bool = False,
    ) -> None:
        """Cotação-base e Rend. %: fechamento oficial; antes dele, a melhor estimativa."""
        data.cotacao_base = self.prices.close(ticker, datacom)
        if data.cotacao_base is None:
            # Fechamento oficial ainda não publicado: o Status Invest já tem o do pregão.
            if status_invest and (card := self._status_invest_card(ticker, datacom)):
                data.cotacao_base = card.cotacao_base
                data.rendimento_pct = card.rendimento_pct
                return
            data.cotacao_base = self._current_price(ticker)
            data.cotacao_provisoria = data.cotacao_base is not None
        data.rendimento_pct = truncate(yield_percent(valor, data.cotacao_base), YIELD_PLACES)

    def _status_invest_card(self, ticker: str, datacom: date) -> statusinvest.Card | None:
        """Card do Status Invest com a mesma data-com e cotação-base, se houver.

        Passada a data-com, a cotação-base dela não muda: o card fica em cache e o Chrome
        só abre para rendimentos novos (ou do dia).
        """
        key = f"{ticker}:{datacom.isoformat()}"
        if cached := self.cards.get(key):
            return statusinvest.Card(
                rendimento=None,
                rendimento_pct=Decimal(cached["rendimento_pct"]),
                cotacao_base=Decimal(cached["cotacao_base"]),
                datacom=datacom,
                data_pagamento=None,
            )
        if self.browser is None:
            return None
        try:
            cards = statusinvest.parse_cards(self.browser.get(statusinvest.page_url(ticker)))
        except AtivosError as exc:
            log.debug("Status Invest indisponível para %s: %s", ticker, exc)
            return None
        for card in cards:
            if card.datacom == datacom and card.cotacao_base and card.rendimento_pct:
                if datacom < date.today():
                    self.cards.set(
                        key,
                        {
                            "cotacao_base": str(card.cotacao_base),
                            "rendimento_pct": str(card.rendimento_pct),
                        },
                    )
                return card
        return None

    def _current_price(self, ticker: str):
        """Cotação do momento na B3; sem ela, a cotação-base fica em branco por ora."""
        try:
            return b3.parse_quote(self.http.get(b3.quote_url(ticker)), ticker)
        except AtivosError as exc:
            log.debug("Cotação provisória de %s indisponível: %s", ticker, exc)
            return None

    def _current_quote(self, ticker: str) -> b3.Quote | None:
        """Cotação e variação do dia na B3; sem elas, a linha fica sem esses dados."""
        try:
            return b3.parse_quote_detail(self.http.get(b3.quote_url(ticker)), ticker)
        except AtivosError as exc:
            log.debug("Cotação de %s indisponível: %s", ticker, exc)
            return None

    def _fill_previous(self, data: FundData, ticker: str, datacom: date, valor: Decimal) -> None:
        data.datacom_anterior = datacom
        data.rendimento_anterior = valor
        try:
            data.cotacao_base_anterior = self.prices.close(ticker, datacom)
        except AtivosError as exc:  # sem a cotação anterior, o resto da linha continua valendo
            log.debug("Cotação-base anterior de %s indisponível: %s", ticker, exc)
            return
        data.rendimento_pct_anterior = truncate(
            yield_percent(valor, data.cotacao_base_anterior), YIELD_PLACES
        )

    def _latest_dividends(
        self, identity: FundIdentity
    ) -> tuple[fundosnet.Dividend | None, fundosnet.Dividend | None]:
        """Rendimento atual e o da data-com anterior a ele (None quando não houver)."""
        notices = fundosnet.parse_search(
            self.http.get(fundosnet.search_url(identity.cnpj), FUNDOSNET_HEADERS)
        )
        # A busca vem do aviso mais novo para o mais antigo: o primeiro com rendimento
        # para o ticker é o atual; o anterior é o primeiro depois dele com data-com mais
        # antiga (um aviso retificado repete a data-com). Os demais nem são baixados.
        current = None
        for notice in notices:
            try:
                dividend = self._notice_dividend(notice.id, identity.ticker)
            except AtivosError:
                if current is None:
                    raise
                # Sem o aviso anterior, o atual continua valendo.
                log.debug("Aviso %s de %s indisponível", notice.id, identity.ticker)
                break
            if dividend is None:
                continue
            if current is None:
                current = dividend
            elif dividend.datacom < current.datacom:
                return current, dividend
        return current, None

    def _notice_dividend(self, notice_id: int, ticker: str) -> fundosnet.Dividend | None:
        key = f"{notice_id}:{ticker}"
        cached = self.notices.get(key)
        if cached is not None:
            return fundosnet.Dividend.from_dict(cached) if cached else None
        dividend = fundosnet.parse_notice(
            self.http.get(fundosnet.document_url(notice_id)), ticker, notice_id
        )
        # {} marca "aviso sem rendimento para este ticker", para não baixar de novo.
        self.notices.set(key, dividend.to_dict() if dividend else {})
        return dividend
