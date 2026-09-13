"""External API perception helpers (LOL Live Client, etc.)."""

from __future__ import annotations

from typing import Any, Optional

import httpx

from sai.paths import load_sai_config


MOCK_LOL_GAMEDATA: dict[str, Any] = {
    "gameData": {"gameTime": 612.5, "gameMode": "CLASSIC", "mapName": "Map11"},
    "activePlayer": {
        "summonerName": "SaiMockPlayer",
        "level": 11,
        "currentGold": 2340.0,
        "championStats": {"attackDamage": 100},
        "fullRunes": {},
    },
    "allPlayers": [
        {
            "summonerName": "SaiMockPlayer",
            "championName": "Ahri",
            "level": 11,
            "scores": {"kills": 3, "deaths": 1, "assists": 5, "creepScore": 120},
            "items": [{"itemID": 1056}, {"itemID": 3020}],
            "summonerSpells": {"summonerSpellOne": {"displayName": "Flash"}, "summonerSpellTwo": {"displayName": "Ignite"}},
            "team": "ORDER",
            "isBot": False,
            "rawChampionName": "Ahri",
        }
    ],
    "events": {"Events": [{"EventName": "GameStart", "EventID": 0}]},
    "_mock": True,
}


def fetch_lol_live_client_data(
    url: Optional[str] = None,
    timeout: Optional[float] = None,
    use_mock_fallback: bool = True,
) -> dict[str, Any]:
    """
    Fetch Riot Live Client Data API.
    Only available during an active game. Never crash — return structured fallback.
    """
    cfg = load_sai_config().get("lol", {})
    url = url or cfg.get("live_client_url", "https://127.0.0.1:2999/liveclientdata/allgamedata")
    timeout = timeout if timeout is not None else float(cfg.get("timeout_seconds", 1.5))
    verify = bool(cfg.get("verify_ssl", False))
    if use_mock_fallback is True:
        use_mock = bool(cfg.get("use_mock_fallback", True))
    else:
        use_mock = use_mock_fallback

    try:
        with httpx.Client(verify=verify, timeout=timeout) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()
            data["_source"] = "live"
            data["_mock"] = False
            return data
    except Exception as exc:  # noqa: BLE001
        if use_mock:
            mock = dict(MOCK_LOL_GAMEDATA)
            mock["_source"] = "mock_fallback"
            mock["_error"] = str(exc)
            return mock
        return {
            "_source": "unavailable",
            "_mock": False,
            "_error": str(exc),
            "available": False,
        }


def summarize_lol_data(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize LOL API payload into a clean context dict. Fields may be missing."""
    if not data or data.get("available") is False:
        return {"available": False, "error": data.get("_error"), "source": data.get("_source")}

    game = data.get("gameData") or {}
    active = data.get("activePlayer") or {}
    players = data.get("allPlayers") or []
    events = (data.get("events") or {}).get("Events") or data.get("events") or []

    me = None
    name = active.get("summonerName") or active.get("riotId") or ""
    for p in players:
        if name and (p.get("summonerName") == name or p.get("riotId") == name):
            me = p
            break
    if me is None and players:
        me = players[0]

    scores = (me or {}).get("scores") or {}
    spells = (me or {}).get("summonerSpells") or {}

    return {
        "available": True,
        "source": data.get("_source", "unknown"),
        "mock": bool(data.get("_mock")),
        "error": data.get("_error"),
        "game_time": game.get("gameTime"),
        "game_mode": game.get("gameMode"),
        "map_name": game.get("mapName"),
        "active_player": name or (me or {}).get("summonerName"),
        "champion": (me or {}).get("championName") or (me or {}).get("rawChampionName"),
        "level": active.get("level") or (me or {}).get("level"),
        "gold": active.get("currentGold"),
        "items": (me or {}).get("items") or [],
        "kda": {
            "kills": scores.get("kills"),
            "deaths": scores.get("deaths"),
            "assists": scores.get("assists"),
            "cs": scores.get("creepScore"),
        },
        "summoner_spells": {
            "one": (spells.get("summonerSpellOne") or {}).get("displayName"),
            "two": (spells.get("summonerSpellTwo") or {}).get("displayName"),
        },
        "players": [
            {
                "name": p.get("summonerName") or p.get("riotId"),
                "champion": p.get("championName"),
                "team": p.get("team"),
                "level": p.get("level"),
            }
            for p in players
        ],
        "events_count": len(events) if isinstance(events, list) else 0,
    }
