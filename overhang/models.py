"""Modelos de dados do pipeline (pydantic)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field

Level = Literal["HIGH", "MEDIUM", "LOW", "UNKNOWN"]
LEVEL_ORDER = {"UNKNOWN": -1, "LOW": 0, "MEDIUM": 1, "HIGH": 2}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class Datum(BaseModel):
    """Um número com fonte. Nada entra no pipeline sem fonte."""
    value: Optional[float] = None
    source: str
    source_url: Optional[str] = None
    fetched_at: datetime = Field(default_factory=now_utc)
    estimate: bool = False
    note: Optional[str] = None


# ---------- configuração por token ----------

class Wallet(BaseModel):
    address: str
    label: str
    attribution_source: str
    source_short: Optional[str] = None   # nome curto da fonte da atribuição, vai para o rodapé do card


class UnlockWindow(BaseModel):
    """Quando as fontes divergem sobre o dia de um cliff: o evento do DefiLlama que cair na janela é tratado
    como acontecendo no fim dela (from_date..to_date) e aparece no site como data não confirmada."""
    from_date: date
    to_date: date
    note: str            # texto curto em inglês para o site, ex.: "Dec 3 to 9, date unconfirmed"
    source: str


class UnlockEvent(BaseModel):
    """Evento único (cliff)."""
    date: date
    amount: float
    recipients: list[str] = []
    source: str
    source_url: Optional[str] = None


class LinearVesting(BaseModel):
    """Liberação linear entre start e end."""
    start: date
    end: date
    total: float
    cadence: Literal["daily", "monthly"] = "daily"
    recipients: list[str] = []
    source: str
    source_url: Optional[str] = None


class ManualEvent(BaseModel):
    """Fato confirmado que o robô não consegue detectar sozinho (venda, resgate de empréstimo...).
    Só entra com fonte."""
    date: date
    kind: Literal[
        "confirmed_sale",          # venda confirmada pelo emissor/insider
        "loan_exists",             # empréstimo com o token como garantia, saudável
        "loan_liquidation_risk",   # empréstimo elegível p/ liquidação ou resgatado
        "exchange_deposit",        # depósito em corretora reportado
        "non_sale_transfer",       # transferência grande com motivo declarado que não é venda
        "large_holdings",          # saldo grande e destravado do time, reportado (vale por 90 dias)
        "depeg",                   # perda de paridade da stablecoin
        "note",
    ]
    amount_tokens: Optional[float] = None
    amount_usd: Optional[float] = None
    text: str                      # frase curta em inglês, pronta p/ ficha
    source: str
    source_url: Optional[str] = None
    liquidation_price: Optional[float] = None   # preço do token em que o empréstimo fica liquidável (com fonte)
    watch_address: Optional[str] = None         # carteira do devedor, para conferência manual


class BuybackMonth(BaseModel):
    month: str  # YYYY-MM
    usd: float
    source: str
    source_url: Optional[str] = None


class LendingPosition(BaseModel):
    protocol: Literal["aave_v3"]   # ponto de extensão p/ outros protocolos
    chain: str
    pool_address: str
    borrower: str
    label: str


class Stablecoin(BaseModel):
    symbol: str
    chain: str
    address: Optional[str] = None
    decimals: int = 18
    gecko_id: Optional[str] = None   # desempata símbolos repetidos na lista do DefiLlama (ex.: USDe)


class TokenConfig(BaseModel):
    symbol: str
    name: str
    card_no: Optional[str] = None          # ex.: "#3"
    card_url: Optional[str] = None         # página do card no site, quando publicado (ex.: /wlfi)
    card_published: Optional[date] = None  # data em que o card foi postado no X
    lead: Optional[str] = None             # frase de abertura escrita à mão (opcional)
    team_holdings_unlocked: bool = False   # True se os saldos do time já estão destravados (fonte nas notes)
    chain: str
    token_address: Optional[str] = None
    decimals: Optional[int] = None
    coingecko_id: Optional[str] = None
    defillama_slug: Optional[str] = None
    defillama_labels: Optional[list[str]] = None   # séries do DefiLlama a contar como insiders (padrão: insiders + privateSale)
    unlock_day: Optional[int] = None                # dia do mês das parcelas pela fonte oficial; corrige o desvio de 1 ou 2 dias do DefiLlama
    unlock_day_source: Optional[str] = None
    unlock_window: Optional[UnlockWindow] = None
    wallet_coverage: str = "full"                  # "partial": só parte das carteiras do time tem atribuição pública
    buyback_note: Optional[str] = None             # frase extra na linha de stablecoin/recompras (ex.: recompra aprovada mas parada)
    unreviewed: list[str] = []                     # sinais ainda não pesquisados (loans, stable_buyback) -> n/a
    team_wallets: list[Wallet] = []
    treasury_wallets: list[Wallet] = []
    exchange_addresses: list[Wallet] = []
    vesting_pools: list[Wallet] = []         # contas de vesting travado (ex.: Jupiter Lock); só o vigia lê, não entram na nota
    unlock_events: list[UnlockEvent] = []
    no_unlocks_until: Optional[date] = None   # quando o projeto declara que não há unlocks antes desta data
    no_unlocks_source: Optional[str] = None
    linear_vesting: list[LinearVesting] = []
    manual_events: list[ManualEvent] = []
    buybacks: list[BuybackMonth] = []
    has_buyback: bool = False
    lending_positions: list[LendingPosition] = []
    stablecoin: Optional[Stablecoin] = None
    circulating_override: Optional[Datum] = None
    notes: str = ""


# ---------- saídas ----------

class SignalResult(BaseModel):
    key: str                      # loans | treasury | unlocks | stable_buyback
    name: str                     # nome exibido na arte (inglês)
    level: Level
    headline: str                 # número grande da linha, ex. "9.6%"
    text: str                     # texto curto em inglês
    inputs: dict = {}
    sources: list[str] = []
    estimate: bool = False
    needs_review: bool = False
    review_notes: list[str] = []


class Card(BaseModel):
    symbol: str
    name: str
    as_of: date
    overall: Level
    lead: str
    signals: list[SignalResult]
    sources_line: str
    needs_review: bool
    review_notes: list[str] = []


def worst(levels: list[str]) -> Level:
    """Nota geral = pior sinal. Se algum sinal for UNKNOWN, só dá para afirmar a nota se outro já for HIGH."""
    if "HIGH" in levels:
        return "HIGH"
    if "UNKNOWN" in levels or not levels:
        return "UNKNOWN"
    return max(levels, key=lambda l: LEVEL_ORDER[l])  # type: ignore[return-value]
