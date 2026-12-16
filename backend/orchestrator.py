import re
from typing import Any, Dict, List, Optional, Tuple

from keyword_extractor import ExtractedIntent, extract_intent, format_voice_reply
from swiggy_mcp import SwiggyFoodMCP, SwiggyMCPError

MAX_COD_AMOUNT = 1000.0

# Per-user isolated state (e.g., "madhuravel", "friend")
USER_SESSIONS: Dict[str, Dict[str, Any]] = {}


def _new_session() -> Dict[str, Any]:
    return {
        "stage": "idle",  # idle | awaiting_restaurant_confirm | awaiting_item_confirm | ready_to_order | tracking
        "language": "English",
        "address_id": None,
        "address_label": "",
        "last_food_keyword": "",
        "last_quantity": 1,
        "last_veg_only": False,
        "restaurant_candidates": [],
        "restaurant_index": 0,
        "selected_restaurant": None,
        "item_candidates": [],
        "item_index": 0,
        "cart_items": [],  # [{"id": str, "name": str, "quantity": int, "price": float}]
        "pending_order": None,
        "active_order": None,
    }


def get_session(user_id: str) -> Dict[str, Any]:
    if user_id not in USER_SESSIONS:
        USER_SESSIONS[user_id] = _new_session()
    return USER_SESSIONS[user_id]


def reset_user_session(user_id: str) -> None:
    USER_SESSIONS[user_id] = _new_session()


# ----------------------------------------------------------------------
# Defensive Swiggy MCP Payload Parsers
# ----------------------------------------------------------------------

def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    match = re.search(r"\d+(?:\.\d+)?", str(val).replace(",", ""))
    return float(match.group(0)) if match else default


def _to_int(val: Any, default: int = 0) -> int:
    return int(round(_to_float(val, float(default))))


def _extract_address(data: Dict[str, Any]) -> Tuple[Optional[str], str]:
    candidates = (
        data.get("addresses")
        or data.get("items")
        or (data.get("data", {}).get("addresses") if isinstance(data.get("data"), dict) else None)
        or []
    )
    if not isinstance(candidates, list) or not candidates:
        return None, ""

    chosen = next(
        (a for a in candidates if isinstance(a, dict) and a.get("isDefault")),
        candidates[0],
    )
    if not isinstance(chosen, dict):
        return None, ""

    addr_id = str(chosen.get("id") or chosen.get("addressId") or "")
    label = (
        chosen.get("addressLine")
        or chosen.get("address")
        or chosen.get("formattedAddress")
        or chosen.get("annotation")
        or "Saved Address"
    )
    return (addr_id or None), str(label)


def _extract_open_restaurants(
    data: Dict[str, Any], sort_pref: str = "default"
) -> List[Dict[str, Any]]:
    raw_list = (
        data.get("restaurants")
        or data.get("items")
        or data.get("results")
        or []
    )
    if not isinstance(raw_list, list):
        return []

    parsed: List[Dict[str, Any]] = []
    for entry in raw_list:
        if not isinstance(entry, dict):
            continue
        info = entry.get("info") if isinstance(entry.get("info"), dict) else entry

        status = str(info.get("availabilityStatus") or "").upper()
        if status and status != "OPEN":
            continue
        if info.get("isOpen") is False:
            continue

        rest_id = str(info.get("id") or info.get("restaurantId") or "")
        name = str(info.get("name") or info.get("restaurantName") or "").strip()
        if not rest_id or not name:
            continue

        sla = info.get("sla") if isinstance(info.get("sla"), dict) else {}
        delivery_mins = _to_int(
            sla.get("deliveryTime")
            or info.get("deliveryTime")
            or info.get("slaString"),
            default=35,
        )
        rating = _to_float(
            info.get("avgRating") or info.get("rating"),
            default=4.0,
        )
        rating_count = _to_int(
            info.get("totalRatings") or info.get("totalRatingsString"),
            default=0,
        )

        parsed.append(
            {
                "id": rest_id,
                "name": name,
                "rating": round(rating, 1),
                "delivery_mins": delivery_mins,
                "rating_count": rating_count,
            }
        )

    if sort_pref == "top_rated":
        parsed.sort(key=lambda r: (r["rating"], r["rating_count"]), reverse=True)
    elif sort_pref == "fastest":
        parsed.sort(key=lambda r: (r["delivery_mins"], -r["rating"]))
    elif sort_pref == "famous":
        parsed.sort(key=lambda r: (r["rating_count"], r["rating"]), reverse=True)

    return parsed


def _walk_menu_items(node: Any, out: List[Dict[str, Any]]) -> None:
    """Recursively collect menu item dicts from nested Swiggy menu/search JSON."""
    if isinstance(node, list):
        for child in node:
            _walk_menu_items(child, out)
        return

    if not isinstance(node, dict):
        return

    item_id = node.get("menuItemId") or node.get("itemId") or node.get("id")
    name = node.get("name") or node.get("itemName")
    has_price = any(
        k in node for k in ("price", "finalPrice", "defaultPrice", "formattedPrice")
    )

    if item_id and name and has_price:
        in_stock = node.get("inStock", True)
        if in_stock is not False and in_stock != 0:
            raw_price = (
                node.get("finalPrice")
                or node.get("price")
                or node.get("defaultPrice")
                or node.get("formattedPrice")
            )
            price = _to_float(raw_price, default=0.0)
            # Handle payloads that send prices in paise (e.g. 12000 -> ₹120)
            if price >= 5000 and price % 10 == 0:
                price = round(price / 100.0, 2)

            out.append(
                {
                    "id": str(item_id),
                    "name": str(name).strip(),
                    "price": round(price, 2),
                    "is_veg": bool(
                        node.get("isVeg")
                        or str(node.get("vegClassifier", "")).upper() == "VEG"
                    ),
                }
            )
        return

    for val in node.values():
        if isinstance(val, (dict, list)):
            _walk_menu_items(val, out)


def _extract_matching_items(
    data: Dict[str, Any], keyword: str, veg_only: bool = False
) -> List[Dict[str, Any]]:
    collected: List[Dict[str, Any]] = []
    _walk_menu_items(data, collected)

    seen: set[str] = set()
    unique_items: List[Dict[str, Any]] = []
    for item in collected:
        if item["id"] in seen:
            continue
        if veg_only and not item["is_veg"]:
            continue
        seen.add(item["id"])
        unique_items.append(item)

    if not keyword.strip():
        return unique_items[:10]

    tokens = [t for t in re.findall(r"[a-z0-9]+", keyword.lower()) if len(t) > 1]

    def score(item: Dict[str, Any]) -> Tuple[int, float]:
        lname = item["name"].lower()
        exact_phrase = 5 if keyword.lower() in lname else 0
        token_hits = sum(1 for tok in tokens if tok in lname)
        return (exact_phrase + token_hits, -item["price"])

    matched = [it for it in unique_items if score(it)[0] > 0]
    pool = matched if matched else unique_items
    pool.sort(key=score, reverse=True)
    return pool[:10]


def _build_pending_order(
    session: Dict[str, Any], swiggy_cart_data: Optional[Dict[str, Any]] = None
) -> Optional[Dict[str, Any]]:
    cart_items = session.get("cart_items") or []
    if not cart_items:
        return None

    local_total = sum(it["price"] * it["quantity"] for it in cart_items)
    live_total = local_total

    if isinstance(swiggy_cart_data, dict):
        for key in ("finalAmount", "payableAmount", "totalAmount", "cartTotal", "grandTotal"):
            if key in swiggy_cart_data and swiggy_cart_data[key] is not None:
                parsed_total = _to_float(swiggy_cart_data[key], default=0.0)
                if parsed_total > 0:
                    live_total = parsed_total
                    break

    rest = session.get("selected_restaurant") or {}
    return {
        "restaurant_name": rest.get("name", "Swiggy Restaurant"),
        "delivery_address": session.get("address_label", "Saved Address"),
        "items": [
            {
                "name": it["name"],
                "quantity": int(it["quantity"]),
                "price": round(float(it["price"]) * int(it["quantity"]), 2),
            }
            for it in cart_items
        ],
        "total_amount": round(live_total, 2),
        "payment_method": "Cash",
    }


def _extract_tracking_summary(
    data: Dict[str, Any], fallback_order: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    fb = fallback_order or {}

    order_obj: Dict[str, Any] = data
    if isinstance(data.get("order"), dict):
        order_obj = data["order"]
    elif isinstance(data.get("orders"), list) and data["orders"]:
        first = data["orders"][0]
        if isinstance(first, dict):
            order_obj = first

    order_id = str(
        order_obj.get("orderId")
        or order_obj.get("order_id")
        or order_obj.get("id")
        or fb.get("order_id")
        or ""
    )
    restaurant_name = str(
        order_obj.get("restaurantName")
        or order_obj.get("restaurant_name")
        or fb.get("restaurant_name")
        or "Your Restaurant"
    )
    status_raw = str(
        order_obj.get("orderStatus")
        or order_obj.get("status")
        or order_obj.get("deliveryStatus")
        or fb.get("status")
        or "Order Confirmed"
    )
    eta = str(
        order_obj.get("eta")
        or order_obj.get("estimatedDeliveryTime")
        or order_obj.get("deliveryTime")
        or fb.get("eta")
        or "Updating shortly"
    )
    rider_name = str(
        order_obj.get("deliveryPartnerName")
        or order_obj.get("riderName")
        or (order_obj.get("deliveryExecutive") or {}).get("name", "")
        or ""
    ).strip()

    status_lower = status_raw.lower()
    if any(w in status_lower for w in ("deliver", "completed")) and "out" not in status_lower:
        step = 3
        friendly_stage = "Delivered"
    elif any(w in status_lower for w in ("out", "picked", "way", "arriving", "on_the_way")):
        step = 2
        friendly_stage = "Out for delivery"
    elif any(w in status_lower for w in ("prepar", "cook", "accepted", "kitchen")):
        step = 1
        friendly_stage = "Being prepared"
    else:
        step = 0
        friendly_stage = "Order confirmed"

    return {
        "order_id": order_id,
        "restaurant_name": restaurant_name,
        "status": friendly_stage,
        "raw_status": status_raw,
        "eta": eta,
        "rider_name": rider_name,
        "progress_step": step,
        "total_amount": fb.get("total_amount", _to_float(order_obj.get("orderTotal"), 0.0)),
        "items": fb.get("items", []),
        "delivery_address": fb.get("delivery_address", ""),
    }


# ----------------------------------------------------------------------
# Hardcoded MCP Step Helpers
# ----------------------------------------------------------------------

async def _ensure_address(session: Dict[str, Any], mcp: SwiggyFoodMCP) -> str:
    if session.get("address_id"):
        return str(session["address_id"])

    addr_data = await mcp.get_addresses()
    addr_id, addr_label = _extract_address(addr_data)
    if not addr_id:
        raise SwiggyMCPError(
            "I could not find a saved delivery address on your Swiggy account. "
            "Please add an address in Swiggy first."
        )

    session["address_id"] = addr_id
    session["address_label"] = addr_label
    return addr_id


async def _fetch_menu_and_propose_item(
    session: Dict[str, Any], mcp: SwiggyFoodMCP
) -> str:
    address_id = await _ensure_address(session, mcp)
    rest = session["selected_restaurant"]
    keyword = session.get("last_food_keyword", "").strip()
    veg_only = bool(session.get("last_veg_only", False))

    items: List[Dict[str, Any]] = []
    if keyword:
        try:
            menu_search = await mcp.search_menu(
                address_id=address_id,
                query=keyword,
                restaurant_id=rest["id"],
                veg_only=veg_only,
            )
            items = _extract_matching_items(menu_search, keyword, veg_only=veg_only)
        except SwiggyMCPError:
            items = []

    if not items:
        full_menu = await mcp.get_restaurant_menu(
            address_id=address_id,
            restaurant_id=rest["id"],
        )
        items = _extract_matching_items(full_menu, keyword, veg_only=veg_only)

    if not items:
        session["stage"] = "ready_to_order" if session["cart_items"] else "idle"
        return (
            f"I opened {rest['name']}, but could not find '{keyword or 'that dish'}' "
            "in stock right now. Tell me another dish or restaurant to try."
        )

    session["item_candidates"] = items
    session["item_index"] = 0
    session["stage"] = "awaiting_item_confirm"

    dish = items[0]
    qty = max(1, int(session.get("last_quantity", 1)))
    price_part = f" for {dish['price']:.0f} rupees each" if dish["price"] > 0 else ""
    return (
        f"At {rest['name']}, I found {dish['name']}{price_part}. "
        f"Should I add {qty} to your cart? Say Yes to add, or Next to hear another item."
    )


async def _sync_cart_with_swiggy(
    session: Dict[str, Any], mcp: SwiggyFoodMCP
) -> Dict[str, Any]:
    address_id = await _ensure_address(session, mcp)
    rest = session["selected_restaurant"]

    payload_items = [
        {"menuItemId": it["id"], "quantity": int(it["quantity"])}
        for it in session["cart_items"]
    ]

    cart_resp = await mcp.update_food_cart(
        address_id=address_id,
        restaurant_id=rest["id"],
        restaurant_name=rest["name"],
        cart_items=payload_items,
    )

    try:
        live_cart = await mcp.get_food_cart(
            address_id=address_id,
            restaurant_name=rest["name"],
        )
    except SwiggyMCPError:
        live_cart = cart_resp

    pending = _build_pending_order(session, live_cart)
    session["pending_order"] = pending
    return pending or {}


def _get_context_hint(session: Dict[str, Any]) -> str:
    stage = session["stage"]
    if stage == "awaiting_restaurant_confirm":
        cands = session.get("restaurant_candidates") or []
        idx = session.get("restaurant_index", 0)
        if 0 <= idx < len(cands):
            return f"Proposed restaurant: {cands[idx]['name']}. Waiting for Yes/No/Next."
    if stage == "awaiting_item_confirm":
        cands = session.get("item_candidates") or []
        idx = session.get("item_index", 0)
        if 0 <= idx < len(cands):
            return f"Proposed dish: {cands[idx]['name']}. Waiting for Yes/No/Next to add to cart."
    if stage == "ready_to_order" and session.get("selected_restaurant"):
        return f"Cart open at {session['selected_restaurant']['name']}. User can add more dishes or tap Confirm."
    if stage == "tracking" and session.get("active_order"):
        return f"Tracking active order from {session['active_order'].get('restaurant_name', '')}."
    return "No active restaurant or cart yet."


# ----------------------------------------------------------------------
# Public Entrypoints Called by FastAPI (main.py)
# ----------------------------------------------------------------------

async def handle_user_turn(
    user_id: str,
    access_token: str,
    text: Optional[str] = None,
    audio_bytes: Optional[bytes] = None,
    audio_mime_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Extract keywords with Gemini, then run hardcoded Swiggy MCP calls with confirmations."""
    session = get_session(user_id)
    mcp = SwiggyFoodMCP(access_token)

    parsed: ExtractedIntent = await extract_intent(
        stage=session["stage"],
        context_hint=_get_context_hint(session),
        text=text,
        audio_bytes=audio_bytes,
        audio_mime_type=audio_mime_type,
    )

    if parsed.language:
        session["language"] = parsed.language

    english_reply = ""
    redirect_to: Optional[str] = None

    # 1. Live Order Tracking Request
    if parsed.intent == "track_order":
        tracking = await get_live_order_tracking(
            user_id=user_id,
            access_token=access_token,
            language=session["language"],
        )
        return {
            "transcript": parsed.transcript,
            "reply": tracking["reply"],
            "stage": session["stage"],
            "pending_order": session["pending_order"],
            "active_order": tracking["tracking"],
            "redirect_to": "tracking" if tracking["tracking"].get("order_id") else None,
        }

    # 2. Clear Cart
    if parsed.intent == "clear_cart":
        try:
            await mcp.flush_food_cart()
        except SwiggyMCPError:
            pass
        session["cart_items"] = []
        session["pending_order"] = None
        session["selected_restaurant"] = None
        session["stage"] = "idle"
        english_reply = "Your cart is cleared. Tell me what you feel like eating now."

    # 3. Remove Specific Item from Cart
    elif parsed.intent == "remove_item":
        target = parsed.food_keyword.lower().strip()
        before = len(session["cart_items"])
        session["cart_items"] = [
            it for it in session["cart_items"]
            if not (target and target in it["name"].lower())
        ]
        if len(session["cart_items"]) == before:
            english_reply = "I did not see that item in your cart. Say the dish name again to remove it."
        elif not session["cart_items"]:
            try:
                await mcp.flush_food_cart()
            except SwiggyMCPError:
                pass
            session["pending_order"] = None
            session["stage"] = "idle"
            english_reply = f"Removed {parsed.food_keyword}. Your cart is now empty."
        else:
            pending = await _sync_cart_with_swiggy(session, mcp)
            english_reply = (
                f"Removed {parsed.food_keyword}. Your updated cart total is "
                f"{pending.get('total_amount', 0):.0f} rupees."
            )

    # 4. Confirming a Proposed Restaurant
    elif session["stage"] == "awaiting_restaurant_confirm" and parsed.intent in (
        "confirm_yes",
        "reject_no",
        "pick_option",
    ):
        cands = session["restaurant_candidates"]
        if parsed.intent == "reject_no":
            next_idx = session["restaurant_index"] + 1
            if next_idx < len(cands):
                session["restaurant_index"] = next_idx
                r = cands[next_idx]
                english_reply = (
                    f"Next option is {r['name']}, rated {r['rating']} stars, "
                    f"delivering in about {r['delivery_mins']} minutes. "
                    "Should I open their menu? Say Yes or Next."
                )
            else:
                session["stage"] = "idle"
                english_reply = (
                    "Those were the top open restaurants nearby. "
                    "Tell me another dish or restaurant name to search."
                )
        else:
            idx = (
                parsed.option_index - 1
                if parsed.intent == "pick_option" and 1 <= parsed.option_index <= len(cands)
                else session["restaurant_index"]
            )
            chosen_rest = cands[idx]
            prev_rest = session.get("selected_restaurant")
            # Swiggy carts are single-restaurant; clear local items if switching restaurants
            if prev_rest and prev_rest.get("id") != chosen_rest["id"]:
                session["cart_items"] = []
                session["pending_order"] = None

            session["selected_restaurant"] = chosen_rest
            english_reply = await _fetch_menu_and_propose_item(session, mcp)

    # 5. Confirming a Proposed Dish to Add to Cart
    elif session["stage"] == "awaiting_item_confirm" and parsed.intent in (
        "confirm_yes",
        "reject_no",
        "pick_option",
    ):
        cands = session["item_candidates"]
        if parsed.intent == "reject_no":
            next_idx = session["item_index"] + 1
            if next_idx < len(cands):
                session["item_index"] = next_idx
                dish = cands[next_idx]
                qty = max(1, int(session.get("last_quantity", 1)))
                english_reply = (
                    f"How about {dish['name']} for {dish['price']:.0f} rupees? "
                    f"Should I add {qty} to your cart? Say Yes or Next."
                )
            else:
                session["stage"] = "ready_to_order" if session["cart_items"] else "idle"
                english_reply = (
                    "No more matching dishes here. Ask for another dish name or restaurant."
                )
        else:
            idx = (
                parsed.option_index - 1
                if parsed.intent == "pick_option" and 1 <= parsed.option_index <= len(cands)
                else session["item_index"]
            )
            dish = cands[idx]
            qty = max(1, int(session.get("last_quantity", 1)))

            current_total = sum(
                it["price"] * it["quantity"] for it in session["cart_items"]
            )
            projected_total = current_total + (dish["price"] * qty)
            if projected_total > MAX_COD_AMOUNT:
                english_reply = (
                    f"Adding {qty} {dish['name']} would bring your total to "
                    f"{projected_total:.0f} rupees, which is over Swiggy's 1,000 rupee "
                    "Cash on Delivery limit. Try a smaller quantity or a different dish."
                )
            else:
                existing = next(
                    (it for it in session["cart_items"] if it["id"] == dish["id"]),
                    None,
                )
                if existing:
                    existing["quantity"] += qty
                else:
                    session["cart_items"].append(
                        {
                            "id": dish["id"],
                            "name": dish["name"],
                            "quantity": qty,
                            "price": dish["price"],
                        }
                    )

                pending = await _sync_cart_with_swiggy(session, mcp)
                session["stage"] = "ready_to_order"
                total_amt = pending.get("total_amount", projected_total)
                english_reply = (
                    f"Added {qty} {dish['name']} to your cart. "
                    f"Your total is {total_amt:.0f} rupees with Cash on Delivery. "
                    "Tell me if you want anything else, or tap the purple Confirm button to order."
                )

    # 6. Voice "Yes" when cart is already ready -> remind user to tap Confirm for safety
    elif session["stage"] == "ready_to_order" and parsed.intent == "confirm_yes":
        total = (session.get("pending_order") or {}).get("total_amount", 0)
        english_reply = (
            f"For safety, please tap the purple Confirm button on your screen "
            f"to place your {total:.0f} rupee Cash on Delivery order."
        )

    # 7. New Food / Restaurant Search
    elif parsed.intent == "search_food" or parsed.food_keyword or parsed.restaurant_keyword:
        address_id = await _ensure_address(session, mcp)
        if parsed.food_keyword:
            session["last_food_keyword"] = parsed.food_keyword
        session["last_quantity"] = max(1, parsed.quantity or 1)
        session["last_veg_only"] = parsed.veg_only

        # Adding another dish from the same open restaurant
        if (
            session.get("selected_restaurant")
            and session["stage"] == "ready_to_order"
            and parsed.food_keyword
            and not parsed.restaurant_keyword
            and parsed.sort_preference == "default"
        ):
            english_reply = await _fetch_menu_and_propose_item(session, mcp)
        else:
            search_query = (
                parsed.restaurant_keyword
                or parsed.food_keyword
                or session.get("last_food_keyword")
                or "popular"
            )
            search_data = await mcp.search_restaurants(
                address_id=address_id,
                query=search_query,
            )
            open_restaurants = _extract_open_restaurants(
                search_data, sort_pref=parsed.sort_preference
            )

            if not open_restaurants:
                english_reply = (
                    f"I could not find any open restaurants for '{search_query}' "
                    "delivering to your address right now. Try another dish or name."
                )
            else:
                session["restaurant_candidates"] = open_restaurants[:6]
                session["restaurant_index"] = 0
                session["stage"] = "awaiting_restaurant_confirm"
                top = open_restaurants[0]
                dish_hint = (
                    f" for {session['last_food_keyword']}"
                    if session.get("last_food_keyword")
                    else ""
                )
                english_reply = (
                    f"I found {top['name']}, rated {top['rating']} stars, "
                    f"delivering in about {top['delivery_mins']} minutes. "
                    f"Should I check their menu{dish_hint}? Say Yes, or say Next for another restaurant."
                )

    # 8. Small Talk / Fallback
    else:
        if session["stage"] == "ready_to_order" and session.get("pending_order"):
            total = session["pending_order"]["total_amount"]
            english_reply = (
                f"Your cart total is {total:.0f} rupees. "
                "Tap the purple Confirm button to place your Cash on Delivery order, "
                "or tell me another dish to add."
            )
        else:
            english_reply = (
                "Hi! Tell me what dish or restaurant you want, "
                "like masala dosa or biryani, and I will check Swiggy for you."
            )

    spoken_reply = await format_voice_reply(english_reply, session["language"])

    return {
        "transcript": parsed.transcript,
        "reply": spoken_reply,
        "stage": session["stage"],
        "pending_order": session["pending_order"],
        "active_order": session["active_order"],
        "redirect_to": redirect_to,
    }


async def confirm_and_place_order(
    user_id: str, access_token: str
) -> Dict[str, Any]:
    """Explicit human-tap COD checkout. Never called by Gemini."""
    session = get_session(user_id)
    pending = session.get("pending_order")
    address_id = session.get("address_id")

    if not pending or not pending.get("items"):
        raise ValueError("Your cart is empty. Add an item before confirming.")
    if not address_id:
        raise ValueError("Delivery address is missing. Please try searching again.")

    total = float(pending.get("total_amount", 0))
    if total > MAX_COD_AMOUNT:
        raise ValueError(
            f"Cart total ₹{total:.0f} exceeds Swiggy's ₹{MAX_COD_AMOUNT:.0f} "
            "Cash on Delivery limit. Remove an item first."
        )

    mcp = SwiggyFoodMCP(access_token)
    # Single non-retried call — place_food_order is not idempotent
    raw_order = await mcp.place_food_order(
        address_id=str(address_id),
        payment_method="Cash",
    )

    active_order = _extract_tracking_summary(
        raw_order,
        fallback_order={
            "restaurant_name": pending["restaurant_name"],
            "total_amount": total,
            "items": pending["items"],
            "delivery_address": pending["delivery_address"],
            "status": "Order Confirmed",
            "eta": "25-35 mins",
        },
    )

    session["active_order"] = active_order
    session["pending_order"] = None
    session["cart_items"] = []
    session["stage"] = "tracking"

    english_reply = (
        f"Order placed! Your Cash on Delivery order from {active_order['restaurant_name']} "
        f"for {total:.0f} rupees is confirmed. Taking you to live order tracking now."
    )
    spoken_reply = await format_voice_reply(english_reply, session["language"])

    return {
        "reply": spoken_reply,
        "redirect_to": "tracking",
        "active_order": active_order,
    }


async def get_live_order_tracking(
    user_id: str,
    access_token: str,
    order_id: Optional[str] = None,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    """Hardcoded track_food_order call + spoken status summary."""
    session = get_session(user_id)
    mcp = SwiggyFoodMCP(access_token)
    target_order_id = order_id or (session.get("active_order") or {}).get("order_id") or None

    try:
        raw_track = await mcp.track_food_order(order_id=target_order_id)
    except SwiggyMCPError:
        raw_track = await mcp.get_food_orders()

    summary = _extract_tracking_summary(raw_track, fallback_order=session.get("active_order"))
    if summary.get("order_id"):
        session["active_order"] = summary

    rider_part = f" Your delivery partner is {summary['rider_name']}." if summary["rider_name"] else ""
    english_reply = (
        f"Your order from {summary['restaurant_name']} is currently {summary['status'].lower()}. "
        f"Estimated arrival is {summary['eta']}.{rider_part}"
    )
    spoken_reply = await format_voice_reply(
        english_reply, language or session.get("language", "English")
    )

    return {
        "tracking": summary,
        "reply": spoken_reply,
    }


async def handle_tracking_voice_query(
    user_id: str,
    access_token: str,
    audio_bytes: Optional[bytes] = None,
    audio_mime_type: Optional[str] = None,
    text: Optional[str] = None,
    order_id: Optional[str] = None,
) -> Dict[str, Any]:
    """On-demand voice-over tracking whenever the user asks on the Tracking page."""
    session = get_session(user_id)
    parsed = await extract_intent(
        stage="tracking",
        context_hint="User is on the live order tracking screen asking about delivery progress.",
        text=text,
        audio_bytes=audio_bytes,
        audio_mime_type=audio_mime_type,
    )
    if parsed.language:
        session["language"] = parsed.language

    result = await get_live_order_tracking(
        user_id=user_id,
        access_token=access_token,
        order_id=order_id,
        language=session["language"],
    )
    return {
        "transcript": parsed.transcript,
        "reply": result["reply"],
        "tracking": result["tracking"],
    }