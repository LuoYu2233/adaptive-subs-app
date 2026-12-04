"""Which model writes the glosses and translations. All of them speak the OpenAI chat API.

"cloud" is our own paid service: the user enters an activation code instead of an API key, and the
requests go through our relay (adaptive-subs-relay), which forwards them to DeepSeek with our key.

Speech recognition is always Xiaomi MiMo (asr.py); only the annotation model is a choice.
Prices: USD per 1M tokens (input, cached input, output), from each provider's price page (Nov 2026).
DeepSeek bills peak-hour rates shown here and half off-peak.
"""

from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

PROVIDERS = {
    "cloud": {
        "name": "官方服务", "model": "deepseek-flash", "base_url": "https://api.minigwen.online/v1", "key": "ADAPTIVE_SUBS_CODE",
        "price": (0.30, 0.006, 1.20),       # what the relay pays upstream; only used for the console cost line
        "note": "购买 token 后把激活码填进来就能用，不用自己注册和申请 API key",
    },
    "openai": {
        "name": "OpenAI GPT", "model": "gpt-6-luna", "base_url": None, "key": "OPENAI_API_KEY",
        "price": (0.10, 0.01, 0.50),
        "note": "国内需要翻墙和海外付款方式",
    },
    "deepseek": {
        "name": "DeepSeek", "model": "deepseek-flash", "base_url": "https://api.deepseek.com", "key": "DEEPSEEK_API_KEY",
        "price": (0.30, 0.006, 1.20),
        "note": "国内可直接使用",
    },
    "mimo": {
        "name": "小米 MiMo", "model": "mimo-v2.6-flash", "base_url": "https://api.xiaomimimo.com/v1", "key": "MIMO_API_KEY",
        "price": (0.14, 0.014, 0.28),
        "note": "国内可直接使用；和语音识别共用一个 key",
    },
}
DEFAULT = "deepseek"
CLOUD = "cloud"
BUY_URL = "https://ifdian.net/item/5c54834ceffb11f18064525400c8052f"   # 爱发电 token-pack product (shown on the settings page)

_clients: dict = {}
_lock = threading.Lock()


def current() -> str:
    p = os.environ.get("ANNOTATION_PROVIDER", "").strip().lower()
    if p in PROVIDERS:
        return p
    if os.environ.get("OPENAI_API_KEY") and not os.environ.get("ANNOTATION_PROVIDER"):
        return "openai"           # older setups: only an OpenAI key in .env
    return DEFAULT


def model(provider: str | None = None) -> str:
    p = provider or current()
    return os.environ.get("OPENAI_MODEL") if p == "openai" and os.environ.get("OPENAI_MODEL") else PROVIDERS[p]["model"]


def has_key(provider: str | None = None) -> bool:
    return bool(os.environ.get(PROVIDERS[provider or current()]["key"]))


def client(provider: str | None = None):
    p = provider or current()
    key = os.environ.get(PROVIDERS[p]["key"], "")
    with _lock:
        c = _clients.get((p, key))
        if c is None:
            from openai import OpenAI
            c = _clients[(p, key)] = OpenAI(api_key=key, base_url=base_url(p), max_retries=3, timeout=120)
        return c


def reset_clients():
    with _lock:
        _clients.clear()
        _account_cache.clear()


def base_url(provider: str) -> str | None:
    return os.environ.get(f"{provider.upper()}_BASE_URL") or PROVIDERS[provider]["base_url"]


def normalize_code(code: str) -> str:
    """Activation codes are shown as AS-XXXX-XXXX-XXXX-XXXX; accept any case, spaces or missing dashes."""
    raw = "".join(ch for ch in code.upper() if ch.isalnum())
    if len(raw) == 18 and raw.startswith("AS"):
        return "AS-" + "-".join(raw[i:i + 4] for i in range(2, 18, 4))
    return raw


class AccountError(Exception):
    """The provider refused us for account reasons (bad key or code, no credit left, expired).
    Retrying won't help; the message is meant for the user."""


def account_error(e, provider: str | None = None) -> AccountError | None:
    """An AccountError for API errors that are about the key/code or credit, else None."""
    status = getattr(e, "status_code", None)
    if status not in (401, 402, 403):
        return None
    p = provider or current()
    if p == CLOUD:
        msg = ""
        body = getattr(e, "body", None)
        if isinstance(body, dict):
            err = body.get("error") if isinstance(body.get("error"), dict) else body
            msg = str(err.get("message") or "")
        msg = msg or {401: "激活码无效", 402: "token 已用完，请续费", 403: "激活码已过期或已停用"}[status]
        return AccountError(f"官方服务：{msg}")
    name = PROVIDERS[p]["name"]
    return AccountError(f"{name} 的 API key 无效：请在「程序设置」里检查" if status == 401 else
                        f"{name} 账户余额不足：请充值后重试" if status == 402 else
                        f"{name} 拒绝了请求（HTTP 403）：请检查 API key 的权限")


_account_cache: dict = {}


def cloud_account(max_age: float = 0) -> dict:
    """Remaining credit of the activation code, from the relay's /v1/account:
    {"remaining_ratio", "estimated_hours_left", "activated_at", "expires_at"}.
    Raises AccountError (bad / expired code) or another exception (network)."""
    code = os.environ.get(PROVIDERS[CLOUD]["key"], "")
    if not code:
        raise AccountError("还没有填写激活码")
    hit = _account_cache.get(code)
    if hit and max_age and time.time() - hit[0] < max_age:
        return hit[1]
    import httpx
    r = httpx.get(base_url(CLOUD).rstrip("/") + "/account", headers={"Authorization": f"Bearer {code}"}, timeout=10)
    if r.status_code != 200:
        try:
            body = r.json()
        except ValueError:
            body = None
        err = account_error(SimpleNamespace(status_code=r.status_code, body=body), CLOUD)
        if err:
            raise err
        raise RuntimeError(f"官方服务暂时连不上（HTTP {r.status_code}）")
    data = r.json()
    _account_cache[code] = (time.time(), data)
    return data


def fmt_tokens(n: float) -> str:
    """4321000 -> '432.1 万'."""
    if abs(n) >= 10_000:
        v = n / 10_000
        s = f"{v:.1f}".rstrip("0").rstrip(".") if abs(v) < 1000 else f"{v:.0f}"
        return f"{s} 万"
    return str(int(n))


def account_text(acc: dict) -> str:
    """'剩余 432 万 token（约 3.7 小时）· 2027-01-03 到期' for the settings page and the control panel."""
    if (acc.get("remaining_ratio") or 0) <= 0:
        return "token 已用完，请续费"
    hours, tokens = acc.get("estimated_hours_left"), acc.get("remaining_tokens")
    about = f"（约 {hours:g} 小时）" if hours is not None else ""
    parts = [f"剩余 {fmt_tokens(tokens)} token{about}" if tokens is not None else
             f"剩余约 {hours:g} 小时" if hours is not None else f"剩余 {round(100 * acc['remaining_ratio'])}%"]
    if acc.get("expires_at"):
        parts.append(time.strftime("%Y-%m-%d", time.localtime(acc["expires_at"])) + " 到期")
    elif acc.get("valid_days"):
        parts.append(f"首次使用后 {acc['valid_days']} 天有效")
    return " · ".join(parts)


def chat_options(model_name: str, effort: str | None) -> dict:
    """Per-provider way to say how hard to think. The server asks for: none (punctuation), low (lines
    near the viewer, translations) or medium (annotations further ahead).
    Measured on 96 subtitle lines (Nov 2026):
      GPT: reasoning_effort as asked.
      DeepSeek: thinking off ~3 s per batch; thinking on ~12 s, catches a few more context meanings
                -> only for "medium" (work ahead of the viewer).
      MiMo: thinking on ~80 s per batch, too slow for live use -> always off."""
    m = model_name.lower()
    if m.startswith(("gpt-5", "gpt-6", "o")) and effort:
        return {"reasoning_effort": effort}
    if m.startswith("deepseek"):
        if effort in ("medium", "high"):
            return {"reasoning_effort": "low", "extra_body": {"thinking": {"type": "enabled"}}}
        return {"extra_body": {"thinking": {"type": "disabled"}}}
    if m.startswith("mimo"):
        return {"extra_body": {"thinking": {"type": "disabled"}}}
    return {}


def cost_usd(provider: str, usage_total: dict) -> float:
    pin, pcache, pout = PROVIDERS[provider]["price"]
    cached = usage_total.get("cached_input", 0)
    return ((usage_total.get("input", 0) - cached) * pin + cached * pcache + usage_total.get("output", 0) * pout) / 1e6
