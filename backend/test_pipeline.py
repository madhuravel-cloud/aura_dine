import asyncio
import json
import time
from pathlib import Path

from keyword_extractor import GEMINI_MODEL, extract_intent
from swiggy_mcp import SwiggyFoodMCP

BASE_DIR = Path(__file__).resolve().parent


def load_saved_token(user_id: str = "madhuravel") -> str | None:
    session_file = BASE_DIR / "swiggy_sessions.json"
    if not session_file.exists():
        return None
    data = json.loads(session_file.read_text(encoding="utf-8"))
    user_entry = data.get(user_id) or (
        next(iter(data.values()), None) if isinstance(data, dict) else None
    )
    if not isinstance(user_entry, dict):
        return None
    return (
        user_entry.get("access_token")
        or (user_entry.get("tokens") or {}).get("access_token")
    )


async def main() -> None:
    print(f"Interactive Aura Dine tester (model={GEMINI_MODEL})")
    print("Type any food request (or 'quit' to stop).\n")

    token = load_saved_token("madhuravel")
    mcp = SwiggyFoodMCP(token) if token else None
    address_id = None

    if mcp:
        addresses = await mcp.get_addresses()
        addr_list = addresses.get("addresses") or addresses.get("items") or []
        if addr_list:
            address_id = str(addr_list[0].get("id") or addr_list[0].get("addressId"))
            print(f"Connected to Swiggy (addressId={address_id})\n")
    else:
        print("No Swiggy token yet — running Gemini extraction only.\n")

    while True:
        user_text = input("You: ").strip()
        if not user_text or user_text.lower() in {"quit", "exit"}:
            break

        t0 = time.perf_counter()
        parsed = await extract_intent(
            stage="idle",
            context_hint="Interactive terminal test",
            text=user_text,
        )
        dt = time.perf_counter() - t0
        print(f"\n[Gemini {dt:.2f}s] {json.dumps(parsed.model_dump(), indent=2)}")

        query = parsed.restaurant_keyword or parsed.food_keyword
        if mcp and address_id and parsed.intent == "search_food" and query:
            print(f"\n[Swiggy] Searching for '{query}'...")
            res = await mcp.search_restaurants(address_id=address_id, query=query)
            print(json.dumps(res, indent=2)[:600])
        print()


if __name__ == "__main__":
    asyncio.run(main())