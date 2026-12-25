# ATIVOS-CLI

Acompanhe pelo terminal a **data-com**, o **rendimento por cota** e a
**cotação-base** dos seus Fundos Imobiliários (FIIs) e ETFs que distribuem
rendimentos. Os dados vêm das fontes oficiais da B3 e ficam salvos localmente em SQLite.

```text
$ ativos
  Novembro/2026

  FIIs
  Ativo    Data-com   Rendimento   Rend. %   Pagamento  │  Último   Rendimento   Rend. %
  ──────────────────────────────────────────────────────┼───────────────────────────────
  KNCR11   —          —                  —   —          │  30/10    R$ 1,10        1,05%
  MXRF11   —          —                  —   —          │  30/10    R$ 0,095       1,07%

  ETFs
  Ativo    Data-com   Rendimento   Rend. %   Pagamento  │  Último   Rendimento   Rend. %
  ──────────────────────────────────────────────────────┼───────────────────────────────
  DIVD11   06/11      R$ 0,1825      0,32%   16/11      │  06/10    R$ 0,131       0,19%
  NDIV11   09/11      R$ 0,1916      0,16%   16/11      │  07/10    R$ 0,1369      0,10%
  QQQI11   17/11      a definir          —   08/12      │  20/10    R$ 1,0831      1,17%

  Sem proventos
  Ativo    Cotação         Dia
  ────────────────────────────
  BOVA11   R$ 169,80   ▲ 0,74%
  IVVB11   R$ 483,68   ▼ 0,02%
```

Com `--completo` (`-c`), a carteira, a consulta e a pesquisa mostram a tabela inteira:
cotação-base, valores sem arredondar, Rend. % com 4 casas e o rendimento anterior.

```text
$ ativos --completo

  ETFs
  Ativo    Data-com     Rendimento     Rend. %   Cotação-base   Pagamento   │  Data-com ant.   Rend. ant.     Rend. % ant.
  ──────────────────────────────────────────────────────────────────────────┼─────────────────────────────────────────────
  DIVD11   06/11/2026   R$ 0,1825      0,3152%   R$ 57,89       16/11/2026  │  06/10/2026      R$ 0,131       0,1858%
  NDIV11   09/11/2026   R$ 0,1916249   0,1642%   R$ 116,64      16/11/2026  │  07/10/2026      R$ 0,1368606   0,1020%
```

## Instalação

**Mais fácil:** baixe o instalador do Windows (`ativos-setup-X.Y.Z.exe`) ou o
executável do Linux na página de
[Releases](https://github.com/Gabriel-Richard-dev/ativos-cli/releases/latest).
Não precisa de Python.

Passo a passo completo para Linux e Windows no **[manual de instalação](INSTALL.md)**.
A partir do código:

```sh
git clone https://github.com/Gabriel-Richard-dev/ativos-cli.git
cd ativos-cli
./install.sh                                              # Linux
powershell -ExecutionPolicy Bypass -File .\install.ps1    # Windows (PowerShell)
```

Os scripts usam o [uv](https://docs.astral.sh/uv/) (ou o pipx, se não houver uv).
Depois, abra um novo terminal e execute `ativos --help`.

Se você vai mexer no código, instale em modo editável para o comando acompanhar as
mudanças sem reinstalar: `uv tool install --editable --force .`

## Desinstalação

**Linux**

```sh
./uninstall.sh              # remove o comando e mantém carteira e histórico
./uninstall.sh --purge      # remove também os dados locais (pede confirmação)
```

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1          # mantém os dados
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1 -Purge   # apaga também os dados
```

Os scripts detectam se o comando foi instalado com uv ou pipx. Para apagar os dados
sem confirmação, acrescente `-y` (Linux) ou `-Yes` (Windows).

## Uso

```sh
ativos                       # atualiza a carteira e mostra a tabela
ativos MXRF11                # consulta um ativo
ativos MXRF11 --detalhes     # consulta com todos os detalhes
ativos mxrf                  # sem ticker completo, pesquisa (o mesmo que `ativos search mxrf`)
ativos search "maxi renda"   # pesquisa por nome ou ticker aproximado
ativos add KNCR11            # adiciona à carteira
ativos remove KNCR11         # remove da carteira (mantém o histórico)
ativos remove KNCR11 --purge # remove e apaga o histórico
ativos refresh               # o mesmo que `ativos`, saindo com código 1 se algo falhar
ativos refresh MXRF11        # atualiza só um ativo
ativos history MXRF11        # histórico de consultas gravadas
ativos catalog update        # baixa a lista de fundos usada na pesquisa
ativos catalog status
```

Todos os comandos só imprimem o resultado no terminal. Por padrão, numa tabela enxuta:
datas sem o ano, rendimento com até 4 casas e Rend. % com 2. Quando o rendimento do mês
ainda não saiu, as colunas do mês ficam com traços. Depois do divisor vem o
último rendimento antes do do mês; com menos de 90 colunas, ele vai para uma tabela logo
abaixo. As colunas ficam alinhadas entre FIIs e ETFs. Data-com de hoje em diante fica em destaque. Na tabela completa (`--completo`),
vale o resto desta seção. Na
carteira, os FIIs e os ETFs ficam em tabelas separadas (os títulos "FIIs" e "ETFs" só
aparecem quando há ETFs), cada uma ordenada pela data-com, da mais antiga para a mais
nova; ativos sem data-com ficam no fim. A pesquisa mostra FIIs e ETFs juntos, por
relevância. O `--json` traz o campo `tipo` (`FII` ou `ETF`). As
colunas "ant." trazem o rendimento da data-com anterior (data, valor e Rend. %), para
comparar com o do mês. Em terminais com 122 colunas ou mais, elas ficam à direita de
um divisor; em terminais menores, numa segunda tabela logo abaixo, para nenhuma linha
quebrar. Com menos de 76 colunas, a coluna Pagamento é omitida. O `--detalhes` e o `--json` sempre trazem o rendimento anterior. `Rend. %` é o
rendimento em % da cotação-base (o dividend yield do mês), como o site informa,
cortado em 4 casas decimais (sem arredondar, como o Status Invest) já na coleta,
então o `--json` e o histórico também guardam 4 casas.

A tabela só mostra rendimentos com data-com no mês atual (ou depois). Se a data-com
mais recente de um ativo for de um mês anterior, as colunas do mês aparecem com traços
(`—`) até sair a do mês, e esse último rendimento aparece nas colunas "ant.". O `--json` continua trazendo o último dado, seja de que mês for.

### Em scripts

`show`, `refresh` e `search` aceitam `--json`. O `refresh` sai com código 1 se algum
ativo falhar. O único prompt é a confirmação do `remove`; pule com `-y` ou desligue
com `ATIVOS_NO_INPUT=1`.

## De onde vêm os dados

Os rendimentos vêm das fontes oficiais da B3. Na noite da data-com, antes de a B3
publicar o fechamento oficial, a cotação-base e o Rend. % vêm do
[Status Invest](https://statusinvest.com.br), que já mostra o fechamento do pregão:

| Campo exibido | Fonte | Observação |
|---|---|---|
| Data-com, Rendimento, Pagamento | Aviso aos Cotistas "Rendimentos e Amortizações" no [FundosNet](https://fnet.bmfbovespa.com.br/fnet/publico/abrirGerenciadorDocumentosCVM) | XML estruturado publicado pelo próprio fundo; sai antes de qualquer site |
| Cotação-base | Arquivo diário de cotações da B3 (COTAHIST) | Preço de fechamento na data-com. A B3 publica o arquivo na manhã seguinte |
| Cotação-base, Rend. % (antes do COTAHIST) | Cards "Último rendimento" e "Próximo rendimento" da página do fundo no Status Invest | Usados quando a data base do card é a data-com do aviso, e guardados em cache. O site fica atrás do Cloudflare, então a página é aberta num Chrome sem janela (precisa do Google Chrome instalado). Se o Chrome faltar ou o site bloquear, vale a cotação do momento do [serviço de cotações da B3](https://cotacao.b3.com.br) (atraso de 15 min, inclui o after-market), marcada com `*` como provisória |
| Rend. % | Calculado | Rendimento ÷ cotação-base × 100, cortado em 4 casas (sem arredondar); com `*` quando a cotação é provisória |
| Data-com ant., Rend. ant., Rend. % ant. | Aviso de rendimentos anterior ao atual no FundosNet e COTAHIST da data-com dele | Mesmo cálculo do Rend. %. Um aviso que repete a data-com do atual (retificação) é ignorado |

Para achar os avisos de um fundo no FundosNet é preciso o CNPJ dele, descoberto uma
vez por fundo e guardado em cache:

1. na página do fundo no [fiis.com.br](https://fiis.com.br);
2. se ela não existir ou o site falhar, no cadastro de FIIs dos [dados abertos da CVM](https://dados.cvm.gov.br),
   pelo código do ISIN;
3. para fundos que mudaram de ticker (ex.: MALL11 → PMLL11, cujo ISIN na CVM ainda é
   o antigo), pelo nome oficial do fundo na busca de fundos listados da B3;
4. para os que a CVM não traz (Fiagros, ou fundos que mudaram também de nome, como o
   PCIP11), pela busca de fundos do FundosNet, lendo o CNPJ num aviso do próprio fundo.

Se nada disso achar o fundo, ou se o FundosNet falhar, valem os proventos que a B3
informa para ele (a mesma fonte dos ETFs).

O aviso do FundosNet confirma o CNPJ: ele precisa trazer o ticker procurado. A lista de
fundos da pesquisa vem da B3 (FIIs, Fiagros, FI-Infra e ETFs), com os nomes curtos do
fiis.com.br; se uma das fontes falhar, a pesquisa segue com as outras.

**ETFs** não publicam avisos estruturados no FundosNet. Para eles:

| Campo exibido | Fonte |
|---|---|
| Quais tickers são ETF | Lista de ETFs listados da B3 (ações, renda fixa e imobiliários), guardada em cache por uma semana |
| Data-com, Rendimento, Pagamento | Proventos em dinheiro do fundo no serviço de fundos listados da B3 ("último dia com" e valor por cota). Amortizações ficam de fora; proventos com a mesma data-com são somados |
| Cotação-base | COTAHIST da B3, como nos FIIs; antes dele sair, a cotação do momento da B3, marcada com `*` |
| Data-com ant., Rend. ant., Rend. % ant. | O provento anterior na mesma lista |
| Próximas datas-com (ETFs da Buena Vista, ex.: QQQI11) | Agenda de distribuição publicada no [site da gestora](https://www.buenavista.capital/qqqi11-rentabilidade/) |

Muitos ETFs só declaram o valor no próprio dia da data-com. Para os da Buena Vista, a
gestora divulga antes as datas dos próximos meses: enquanto o mês não tem provento
declarado na B3, a tabela já mostra a data-com prevista e o pagamento, com o
rendimento "a definir". O `--detalhes` e o `--json` (`agenda`) listam as próximas
datas-com. Se o site da gestora falhar, vale só o que a B3 informa.

ETFs que não distribuem rendimentos (ex.: BOVA11, que reinveste os dividendos) ficam
numa tabela "Sem proventos" no fim, com a cotação do momento e a variação do dia
(▲ alta, ▼ queda), da maior alta para a maior queda. Os dois vêm do serviço de cotações
da B3 (`cotacao_atual` e `variacao_dia` no `--json`). Quem distribui ou não é a própria B3
que informa: a lista de proventos dela para o ETF vem vazia.

**Cache e desempenho:** CNPJ, avisos já lidos (um aviso publicado não muda) e os
arquivos de cotações ficam em cache no diretório de dados (`cache/`). Numa atualização
com cache, sobra uma requisição por fundo (a busca dos avisos). Até 4 fundos são
consultados em paralelo.

**Boas práticas de acesso:** intervalo mínimo entre requisições ao mesmo site (0,25 s
no fiis.com.br e 0,1 s nos servidores da B3), no máximo 2 novas tentativas em caso de
falha (3 no serviço de fundos da B3, que às vezes não responde), e identificação como `ativos-cli`. Só consulta quando você pede. O Status
Invest bloqueia acesso automatizado (Cloudflare) e por isso não é usado.

## Cache e falhas

- Toda consulta é gravada no histórico, com sucesso ou falha.
- Uma falha nunca apaga o último dado válido. A tabela mostra o dado anterior e,
  abaixo dela, o ativo que falhou com o motivo.
- Uma resposta sem rendimentos para um ativo que teve algum nos últimos 12 meses conta
  como falha: a B3 às vezes responde vazio por engano.
- Na consulta de um ativo, dados lidos do banco vêm com um aviso de quando foram
  coletados (e se têm mais de 24 horas).
- Remover da carteira mantém o histórico, exceto com `--purge`.

O banco fica no diretório de dados do usuário:

- Linux: `~/.local/share/ativos-cli/ativos.db`
- Windows: `%LOCALAPPDATA%\ativos-cli\ativos.db`

Use `ATIVOS_DATA_DIR` para escolher outro local.

## Solução de problemas

| Sintoma | O que fazer |
|---|---|
| `ativos: command not found` | Abra um novo terminal, ou rode `uv tool update-shell` / `pipx ensurepath` |
| "Catálogo ainda não foi baixado" | `ativos catalog update` |
| "Estrutura da página mudou" | O site mudou o layout. Os dados em cache continuam disponíveis; abra uma issue |
| "Limite de requisições atingido" | Espere alguns minutos e tente de novo |
| Cores estranhas ou ausentes | Defina `NO_COLOR=1` para saída sem cores |
| Quer ver o erro completo | `ativos --debug ...` (ou `ATIVOS_DEBUG=1`) |

## Desenvolvimento

```sh
uv sync                    # cria o ambiente com as dependências de dev
uv run ativos              # roda a partir do código
uv run pytest              # testes offline (fixtures HTML, sem internet)
uv run pytest -m network   # testes de integração com o site real
uv run ruff check . && uv run ruff format .
```

Estrutura:

```text
src/ativos_cli/
├── main.py            # entrada do comando (atalho `ativos TICKER`)
├── cli.py             # comandos Typer
├── config.py          # caminhos, URLs, limites de acesso
├── models/            # modelos Pydantic
├── services/          # regras de negócio, cache e pesquisa
├── scraper/           # FundosNet, B3 (cotações e ETFs), agenda da Buena Vista, fiis.com.br e HTTP
├── repositories/      # SQLite: carteira, snapshots, catálogo
├── ui/                # tema, tabelas, prompts e tela da carteira
└── utils/             # datas e valores monetários
packaging/             # executável (PyInstaller) e instalador do Windows (Inno Setup)
.github/workflows/     # testes no Linux e no Windows; build das Releases
```


## Licença

MIT
