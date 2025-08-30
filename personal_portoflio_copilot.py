# file: crew_trading_copilot.py
# Python 3.10+
import os, json, time, hashlib, uuid, math, datetime as dt
from dataclasses import dataclass, asdict
from typing import List, Dict, Any, Optional

# ---- Optional deps (safe import) ----
try:
    import yfinance as yf
except Exception:
    yf = None

# ---- CrewAI (skeleton-friendly) ----
try:
    from crewai import Agent, Task, Crew, Process
except Exception:
    # Minimal shims if crewai isn't installed; replace with real CrewAI in prod.
    class Agent:
        def __init__(self, role, goal, backstory="", tools=None, allow_delegation=False, verbose=True):
            self.role, self.goal, self.backstory = role, goal, backstory
            self.tools = tools or []
            self.allow_delegation = allow_delegation
            self.verbose = verbose
        def __call__(self, *args, **kwargs): return None
    class Task:
        def __init__(self, description, agent, expected_output=""):
            self.description, self.agent, self.expected_output = description, agent, expected_output
    class Crew:
        def __init__(self, agents, tasks, process=Process.sequential if 'Process' in globals() else None):
            self.agents, self.tasks = agents, tasks
        def kickoff(self, inputs=None): return {"status":"ok","result":"shim"}
    class Process:
        sequential = "sequential"

# ---------------- Config ----------------
TZ_DISPLAY = "Asia/Kolkata"
SCORE_VERSION = "v1.0"

# ---------------- Utilities ----------------
def now_utc_iso() -> str:
    return dt.datetime.utcnow().replace(tzinfo=dt.timezone.utc).isoformat()

def inputs_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]

def to_list(x):
    if x is None: return []
    return x if isinstance(x, list) else [x]

# ---------------- Data Models ----------------
@dataclass
class ScoreCard:
    symbol: str
    horizon: str  # INTRA|SWING|LONG
    action: str   # buy|sell|hold|avoid
    score: int    # 0-100
    expected_return: float
    confidence: float  # 0-1
    time_to_play_out: str
    size_pct_NAV: float
    stop_loss: Optional[float]
    take_profit: Optional[float]
    top_signals: List[str]
    key_news: List[str]
    risks: List[str]
    what_changes_my_mind: str
    asof: str
    data_window: str
    score_version: str
    inputs_hash: str
    price_ref: Optional[float]
    sl_type: str
    tp_type: str
    holding_period_hint: str
    data_gaps: List[str]
    rationale: str

# ---------------- MCP Tools (adapters) ----------------
class MarketAdapter:
    """Swap out to Polygon/NSE later. yfinance if available."""
    def get(self, symbols: List[str], fields: List[str], horizon: str, asof: str, tz: str) -> List[Dict[str, Any]]:
        out = []
        for sym in symbols:
            data_ts = now_utc_iso()
            quote = {"last": None, "bid": None, "ask": None, "volume": None}
            ohlcv = []
            adv = 1_000_000; spread = 0.1
            if yf:
                try:
                    ticker = yf.Ticker(sym)
                    info = ticker.fast_info if hasattr(ticker, "fast_info") else {}
                    quote = {
                        "last": float(info.get("last_price") or info.get("last", 0.0) or 0.0),
                        "bid": float(info.get("bid", 0.0) or 0.0),
                        "ask": float(info.get("ask", 0.0) or 0.0),
                        "volume": int(info.get("last_volume", 0) or info.get("volume", 0) or 0),
                    }
                    period = {"INTRA":"1d","SWING":"1mo","LONG":"6mo"}[horizon]
                    interval = {"INTRA":"5m","SWING":"1d","LONG":"1wk"}[horizon]
                    hist = ticker.history(period=period, interval=interval)
                    for idx, row in hist.tail(60).iterrows():
                        ohlcv.append({
                            "ts": idx.tz_convert("UTC").isoformat() if hasattr(idx, "tz_convert") else idx.isoformat(),
                            "open": float(row["Open"]), "high": float(row["High"]),
                            "low": float(row["Low"]), "close": float(row["Close"]), "vol": float(row["Volume"])
                        })
                    adv = max(1, int(hist["Volume"].tail(20).mean())) if "Volume" in hist else 1_000_000
                    if quote["bid"] and quote["ask"]:
                        spread = round(abs(quote["ask"] - quote["bid"]), 6)
                except Exception:
                    pass
            # Fallback mock if no data
            if quote["last"] is None:
                quote = {"last": 100.0, "bid": 99.9, "ask": 100.1, "volume": 100000}
                ohlcv = [{"ts": data_ts, "open":99.5,"high":100.5,"low":99.0,"close":100.0,"vol":20000}]
            out.append({
                "symbol": sym,
                "instrument_id": sym,   # replace with ISIN mapping if you have it
                "data_timestamp": data_ts,
                "quote": quote,
                "meta": {"adv": adv, "spread": spread, "lot_size": 1, "min_tick": 0.05, "session": "REG"},
                "ohlcv": ohlcv
            })
        return out

class NewsAdapter:
    """Replace with Google News / Benzinga / Moneycontrol. Here we return mock headlines."""
    def fetch(self, tickers: List[str], since: str, asof: str) -> List[Dict[str, Any]]:
        data_ts = now_utc_iso()
        out = []
        for t in tickers:
            out.append({
                "symbol": t, "data_timestamp": data_ts,
                "news": [
                    {"headline": f"{t} earnings preview suggests stable margins", "source":"MockWire",
                     "ts": (dt.datetime.utcnow()-dt.timedelta(hours=4)).replace(tzinfo=dt.timezone.utc).isoformat(),
                     "impact":"neutral","url":"https://example.com","materiality":"earnings"},
                    {"headline": f"{t} announces AI partnership", "source":"MockWire",
                     "ts": (dt.datetime.utcnow()-dt.timedelta(hours=2)).replace(tzinfo=dt.timezone.utc).isoformat(),
                     "impact":"positive","url":"https://example.com","materiality":"partnership"}
                ]
            })
        return out

class PortfolioAdapter:
    """Zerodha/Groww bridge; mocked for now."""
    def read(self) -> Dict[str, Any]:
        return {
            "asof": now_utc_iso(),
            "positions":[
                {"symbol":"INFY","instrument_id":"INFY.NS","qty":100,"avg_price":1520.5,"sector":"IT","exchange":"NSE"},
                {"symbol":"TCS","instrument_id":"TCS.NS","qty":50,"avg_price":3800.0,"sector":"IT","exchange":"NSE"},
            ],
            "funds":{"cash": 200000.0, "margin_used": 50000.0, "available": 150000.0},
            "today_pnl": 1200.0
        }

class RiskService:
    """Simple deterministic checks; replace with your service."""
    def check(self, plan: Dict[str, Any], portfolio: Dict[str, Any], asof: str) -> Dict[str, Any]:
        symbol = plan["symbol"]; side = plan.get("side","BUY")
        suggested = min(plan.get("vol_target_pct", 0.02), 0.05)
        sector_cap = 0.30
        # crude sector exposure
        sector = "IT"
        it_weight = sum(p["qty"]*p["avg_price"] for p in portfolio["positions"] if p.get("sector")=="IT")
        nav = portfolio["funds"]["cash"] + sum(p["qty"]*p["avg_price"] for p in portfolio["positions"])
        it_pct = it_weight / max(1.0, nav)
        status = "PASS"; codes=[]
        if it_pct > 0.28:
            status = "SOFT_FAIL"; codes.append("sector_cap_near_limit")
            suggested = min(suggested, 0.015)
        return {
            "status": status,
            "reason_codes": codes,
            "suggested_size_pct": round(suggested, 4),
            "caps": {"max_name_pct":0.03,"max_sector_pct":sector_cap,"max_adv_pct":0.20,"max_var_pct":0.05},
            "est_slippage_bps": 12,
            "post_trade_limits": {"it_sector_pct": round(min(0.30, it_pct+suggested), 4)}
        }

class ExecutionAdapter:
    """Zerodha/Groww execution; mock preview/place with idempotency + approval."""
    def __init__(self):
        self._previews = {}
        self._orders = {}
    def preview(self, orders: List[Dict[str,Any]], mode: str) -> Dict[str, Any]:
        pid = f"pvw_{uuid.uuid4().hex[:8]}"
        idem = uuid.uuid4().hex[:12]
        est_fees = 200.0; slippage_bps = 10; margin = 50000.0
        ticket = orders[0] if orders else {}
        self._previews[pid] = {"orders": orders, "mode": mode, "approved": False, "idempotency_key": idem}
        return {
            "preview_id": pid, "idempotency_key": idem,
            "est_fees": est_fees, "est_slippage_bps": slippage_bps, "margin_req": margin,
            "oco_supported": True, "partial_fill_policy": "proportional",
            "render_ticket": ticket
        }
    def place(self, approved_preview_id: str, idempotency_key: str, token: str, mode: str) -> Dict[str, Any]:
        prev = self._previews.get(approved_preview_id)
        if not prev: raise ValueError("invalid preview_id")
        if prev["idempotency_key"] != idempotency_key: raise ValueError("idempotency key mismatch")
        if token != "APPROVE": raise PermissionError("invalid approval token")
        oid = f"ord_{uuid.uuid4().hex[:8]}"
        self._orders[oid] = {"status":"PLACED","children":[{"type":"SL"},{"type":"TP"}], "ts": now_utc_iso()}
        return {"order_id": oid, "status":"PLACED", "children":[{"type":"SL"},{"type":"TP"}], "ack_ts": now_utc_iso()}

# --------------- Tool Facade (MCP Surface) ---------------
class Tools:
    def __init__(self):
        self.market = MarketAdapter()
        self.news = NewsAdapter()
        self.portfolio = PortfolioAdapter()
        self.risk = RiskService()
        self.exec = ExecutionAdapter()

    # T1
    def portfolio_read(self) -> Dict[str,Any]:
        return self.portfolio.read()

    # T2
    def market_get(self, symbols: List[str], fields: List[str], horizon: str, asof: str, tz: str) -> List[Dict[str,Any]]:
        return self.market.get(symbols, fields, horizon, asof, tz)

    # T3
    def news_fetch(self, tickers: List[str], since: str, asof: str) -> List[Dict[str,Any]]:
        return self.news.fetch(tickers, since, asof)

    # T4
    def risk_check(self, plan: Dict[str,Any], portfolio: Dict[str,Any], asof: str) -> Dict[str,Any]:
        return self.risk.check(plan, portfolio, asof)

    # T5
    def trade_preview(self, orders: List[Dict[str,Any]], mode: str) -> Dict[str,Any]:
        return self.exec.preview(orders, mode)

    # T6
    def trade_place(self, approved_preview_id: str, idempotency_key: str, token: str, mode: str) -> Dict[str,Any]:
        return self.exec.place(approved_preview_id, idempotency_key, token, mode)

# --------------- Agent Definitions (CrewAI) ---------------
def build_agents(tools: Tools):
    # Prompts are compressed versions of the detailed ones above.
    planner = Agent(
        role="Planner",
        goal="Classify intent {info|score|trade|portfolio|buylist|summary}, extract tickers and horizon.",
        backstory="Routes user requests to specialized agents; asks one clarifying question only if trade info is insufficient.",
        tools=[], verbose=True
    )

    data_news = Agent(
        role="DataNewsAgent",
        goal="Fetch quotes/OHLCV and top news, compute simple features per horizon.",
        backstory="Calls market.get and news.fetch; returns compact feature bundles.",
        tools=[tools.market_get, tools.news_fetch], verbose=True
    )

    scoring = Agent(
        role="ScoringAgent",
        goal="Generate explainable ScoreCards per horizon using simple signals; include 3–5 line rationale.",
        backstory="Uses deterministic rules; no external tools.",
        tools=[], verbose=True
    )

    risk = Agent(
        role="RiskAgent",
        goal="Check limits, size positions, produce PASS/SOFT_FAIL/HARD_FAIL.",
        backstory="Calls portfolio.read and risk.check; outputs sizing and notes.",
        tools=[tools.portfolio_read, tools.risk_check], verbose=True
    )

    execution = Agent(
        role="ExecutionAgent",
        goal="Create preview tickets and place orders only upon approval token.",
        backstory="Uses trade.preview and trade.place with idempotency; handles partial fills logically.",
        tools=[tools.trade_preview, tools.trade_place], verbose=True
    )

    research = Agent(
        role="ResearchSummaryAgent",
        goal="Produce BuyList and EOD summary; connect catalysts to ranked ideas.",
        backstory="Uses market.get/news.fetch and portfolio.read for context.",
        tools=[tools.market_get, tools.news_fetch, tools.portfolio_read], verbose=True
    )

    return planner, data_news, scoring, risk, execution, research

# --------------- Orchestration Helpers ---------------
def compute_features(market_blob: Dict[str,Any]) -> Dict[str,Any]:
    o = market_blob.get("ohlcv", [])
    if not o: return {"trend_slope":0.0,"atr_pct":0.0,"vol_vs_adv":0.0}
    closes = [bar["close"] for bar in o[-10:]]
    slope = (closes[-1] - closes[0]) / max(1e-6, len(closes))
    hi = max(b["high"] for b in o[-14:])
    lo = min(b["low"] for b in o[-14:])
    atr = (hi - lo) / max(1e-6, market_blob["quote"]["last"] or 1.0)
    vol = (o[-1]["vol"] if o else 0.0); adv = market_blob["meta"].get("adv", 1.0)
    return {"trend_slope": round(slope,6), "atr_pct": round(atr*100,3), "vol_vs_adv": round((vol/max(1.0,adv))*100,2)}

def score_from_features(horizon: str, feats: Dict[str,Any], news: List[Dict[str,Any]]) -> Dict[str,Any]:
    base = 50
    if horizon=="INTRA":
        base += 20 if feats["trend_slope"]>0 else -20
        base += -5 if feats["atr_pct"]>3 else 0
        if any(n.get("impact")=="positive" for n in news): base += 5
        if any(n.get("impact")=="negative" for n in news): base -= 5
    elif horizon=="SWING":
        base += 15 if feats["trend_slope"]>0 else -10
    else:
        base += 10  # neutral bias
    return {"score": int(max(0,min(100,base))), "confidence": round(min(1.0,0.5 + abs(feats["trend_slope"])*10),2)}

def build_scorecard(symbol: str, horizon: str, market_blob: Dict[str,Any], news_blob: Dict[str,Any], feats: Dict[str,Any]) -> ScoreCard:
    scoring = score_from_features(horizon, feats, news_blob.get("news",[]))
    last = market_blob["quote"]["last"]
    action = "buy" if scoring["score"]>=60 else ("sell" if scoring["score"]<=40 else "hold")
    expected_return = 0.006 if action=="buy" else (-0.006 if action=="sell" else 0.0)
    sl = round(last * (0.98 if action=="buy" else 1.02), 2) if action in ("buy","sell") else None
    tp = round(last * (1.02 if action=="buy" else 0.98), 2) if action in ("buy","sell") else None
    sc = ScoreCard(
        symbol=symbol, horizon=horizon, action=action,
        score=scoring["score"], expected_return=expected_return,
        confidence=scoring["confidence"], time_to_play_out={"INTRA":"hours","SWING":"days","LONG":"months"}[horizon],
        size_pct_NAV=0.02, stop_loss=sl, take_profit=tp,
        top_signals=[f"trend_slope={feats['trend_slope']}", f"atr_pct={feats['atr_pct']}%", f"vol_vs_adv={feats['vol_vs_adv']}%"],
        key_news=[n["headline"] for n in news_blob.get("news",[])[:3]],
        risks=["liquidity if vol_vs_adv<5%"] if feats["vol_vs_adv"]<5 else [],
        what_changes_my_mind="Opposite move beyond SL; adverse high-materiality news.",
        asof=market_blob["data_timestamp"], data_window="short",
        score_version=SCORE_VERSION,
        inputs_hash=inputs_hash({"feats":feats,"last":last}),
        price_ref=last, sl_type="stop", tp_type="limit",
        holding_period_hint={"INTRA":"same day","SWING":"1–3 weeks","LONG":"3–12 months"}[horizon],
        data_gaps=[],
        rationale=f"{symbol} {horizon}: trend_slope {feats['trend_slope']}, ATR {feats['atr_pct']}%. Score {scoring['score']} with confidence {scoring['confidence']}."
    )
    return sc

# --------------- Example pipeline (end-to-end) ---------------
def run_example():
    tools = Tools()
    planner, data_news, scoring_agent, risk_agent, exec_agent, research_agent = build_agents(tools)

    # Simulate a user question: "Should I sell INFY today?"
    user_intent = {"intent":"trade","horizon":"INTRA","tickers":["INFY"],"side":"SELL","reason":"user asked"}
    asof = now_utc_iso()

    # Data & News
    market = tools.market_get(user_intent["tickers"], ["quote","ohlcv"], user_intent["horizon"], asof, TZ_DISPLAY)
    news = tools.news_fetch(user_intent["tickers"], since=(dt.datetime.utcnow()-dt.timedelta(days=1)).replace(tzinfo=dt.timezone.utc).isoformat(), asof=asof)

    # Join by symbol
    bundle = {}
    for m in market: bundle[m["symbol"]] = {"market": m}
    for n in news: bundle.setdefault(n["symbol"], {})["news"] = n

    # Scoring
    cards: List[ScoreCard] = []
    for sym, blobs in bundle.items():
        feats = compute_features(blobs["market"])
        sc = build_scorecard(sym, user_intent["horizon"], blobs["market"], blobs["news"], feats)
        cards.append(sc)

    # Risk & sizing
    portfolio = tools.portfolio_read()
    chosen = cards[0]
    plan = {"symbol": chosen.symbol, "side": user_intent.get("side","SELL" if chosen.action=="sell" else "BUY"),
            "price_ref": chosen.price_ref, "horizon": chosen.horizon, "vol_target_pct": chosen.size_pct_NAV}
    risk = tools.risk_check(plan, portfolio, asof)

    # Execution preview
    qty = max(1, int((risk["suggested_size_pct"] or 0.01) * (portfolio["funds"]["available"] / max(1.0, chosen.price_ref))))
    order = {"symbol": chosen.symbol, "side": plan["side"], "qty": qty, "type":"MARKET", "sl": chosen.stop_loss, "tp": chosen.take_profit, "time_in_force":"DAY"}
    preview = tools.trade_preview([order], mode="paper")

    # Human approval (simulated)
    approval_token = "APPROVE"
    placement = tools.trade_place(preview["preview_id"], preview["idempotency_key"], approval_token, mode="paper")

    result = {
        "scorecard": [asdict(c) for c in cards],
        "risk": risk,
        "preview": preview,
        "order": placement
    }
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    run_example()
