from difflib import SequenceMatcher
import re
from typing import Any, Dict, List, Optional, Tuple

from keyword_extractor import ExtractedIntent, extract_intent, format_voice_reply
from swiggy_mcp import SwiggyFoodMCP, SwiggyMCPError

MAX_COD_AMOUNT = 1000.0
GENERIC_RESTAURANT_WORDS = {"hotel", "hotels", "restaurant", "restaurants"}
GREETING_WORDS = {"hi", "hello", "hey", "thanks", "thank you", "ok", "okay", "bye"}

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
# Defensive Swiggy MCP Payload Parsers & Name Matcher
# ----------------------------------------------------------------------

def _unwrap(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    inner = data.get("data")
    if isinstance(inner, dict):
        merged = dict(data)
        merged.update(inner)
        return merged
    return data


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    match = re.search(r"\d+(?:\.\d+)?", str(val).replace(",", ""))
    return float(match.group(0)) if match else default


def _to_int(val: Any, default: int = 0) -> int:
    return int(round(_to_float(val, float(default))))


def _normalize_name(text: str, strip_generic: bool = False) -> str:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    if strip_generic:
        filtered = [t for t in tokens if t not in GENERIC_RESTAURANT_WORDS]
        if filtered:
            tokens = filtered
    return " ".join(tokens)


def _name_match_score(query: str, candidate_name: str) -> float:
    """Return 0.0-1.0 similarity between a requested hotel name and a Swiggy restaurant."""
    q_full = _normalize_name(query, strip_generic=False)
    c_full = _normalize_name(candidate_name, strip_generic=False)
    q_core = _normalize_name(query, strip_generic=True)
    c_core = _normalize_name(candidate_name, strip_generic=True)

    if not q_core or not c_core:
        return 0.0
    if q_full == c_full or q_core == c_core:
        return 1.0
    if q_core in c_core or c_core in q_core:
        return 0.92

    q_tokens = set(q_core.split())
    c_tokens = set(c_core.split())
    overlap = len(q_tokens & c_tokens) / max(len(q_tokens), 1)
    fuzzy = SequenceMatcher(None, q_core, c_core).ratio()
    return round(max(fuzzy, 0.7 * overlap + 0.3 * fuzzy), 3)


def _extract_address(data: Dict[str, Any]) -> Tuple[Optional[str], str]:
    body = _unwrap(data)
    candidates = body.get("addresses") or body.get("items") or []
    if not isinstance(candidates, list) or not candidates:
        return None, ""

    resolution = body.get("resolution") if isinstance(body.get("resolution"), dict) else {}
    default_id = str(resolution.get("defaultAddressId") or "")

    chosen = None
    if default_id:
        chosen = next(
            (a for a in candidates if isinstance(a, dict) and str(a.get("id") or "") == default_id),
            None,
        )
    if not chosen:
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
        or chosen.get("addressCategory")
        or chosen.get("annotation")
        or "Saved Address"
    )
    return (addr_id or None), str(label)


def _parse_restaurants(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    body = _unwrap(data)
    raw_list = (
        body.get("restaurants")
        or body.get("items")
        or body.get("results")
        or []
    )
    if not isinstance(raw_list, list):
        return []

    parsed: List[Dict[str, Any]] = []
    for entry in raw_list:
        if not isinstance(entry, dict):
            continue
        info = entry.get("info") if isinstance(entry.get("info"), dict) else entry

        rest_id = str(info.get("id") or info.get("restaurantId") or "")
        name = str(info.get("name") or info.get("restaurantName") or "").strip()
        if not rest_id or not name:
            continue

        status = str(info.get("availabilityStatus") or "").upper()
        is_open = True
        if status and status != "OPEN":
            is_open = False
        if info.get("isOpen") is False:
            is_open = False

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
                "is_open": is_open,
                "availability_status": status or ("OPEN" if is_open else "CLOSED"),
            }
        )

    return parsed


def _rank_restaurants(
    all_restaurants: List[Dict[str, Any]],
    target_name: str = "",
    sort_pref: str = "default",
) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]], bool]:
    """
    Returns (ordered_open_restaurants, closed_exact_match, found_name_match).
    Always prioritizes the hotel name the user actually asked for.
    """
    open_list = [r for r in all_restaurants if r["is_open"]]
    closed_list = [r for r in all_restaurants if not r["is_open"]]

    if target_name.strip():
        scored_open = [
            (_name_match_score(target_name, r["name"]), idx, r)
            for idx, r in enumerate(open_list)
        ]
        scored_closed = [
            (_name_match_score(target_name, r["name"]), idx, r)
            for idx, r in enumerate(closed_list)
        ]

        scored_open.sort(key=lambda t: (t[0], t[2]["rating"], -t[1]), reverse=True)
        scored_closed.sort(key=lambda t: (t[0], -t[1]), reverse=True)

        best_open_score = scored_open[0][0] if scored_open else 0.0
        best_closed_score = scored_closed[0][0] if scored_closed else 0.0

        # Requested hotel matched a closed restaurant much better than any open one
        if best_closed_score >= 0.6 and best_closed_score > best_open_score + 0.15:
            return [t[2] for t in scored_open], scored_closed[0][2], False

        if best_open_score >= 0.55:
            return [t[2] for t in scored_open], None, True

        return [t[2] for t in scored_open], None, False

    if sort_pref == "top_rated":
        open_list.sort(key=lambda r: (r["rating"], r["rating_count"]), reverse=True)
    elif sort_pref == "fastest":
        open_list.sort(key=lambda r: (r["delivery_mins"], -r["rating"]))
    elif sort_pref == "famous":
        open_list.sort(key=lambda r: (r["rating_count"], r["rating"]), reverse=True)

    return open_list, None, False


def _walk_menu_items(node: Any, out: List[Dict[str, Any]]) -> None:
    """Recursively collect menu item dicts from nested Swiggy menu/search JSON."""
    if isinstance(node, list):
        for child in node:
            _walk_menu_items(child, out)
        return

    if not isinstance(node, dict):
        return

    item_id = (
        node.get("menu_item_id")
        or node.get("menuItemId")
        or node.get("itemId")
        or node.get("id")
    )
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
    _walk_menu_items(_unwrap(data), collected)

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

    body = _unwrap(swiggy_cart_data) if isinstance(swiggy_cart_data, dict) else {}
    pricing = body.get("pricing") if isinstance(body.get("pricing"), dict) else {}
    for container in (pricing, body):
        for key in ("finalAmount", "payableAmount", "totalAmount", "cartTotal", "grandTotal", "toPay"):
            if key in container and container[key] is not None:
                parsed_total = _to_float(container[key], default=0.0)
                if parsed_total > 0:
                    live_total = parsed_total
                    break
        if live_total != local_total:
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
    body = _unwrap(data)

    order_obj: Dict[str, Any] = body
    if isinstance(body.get("order"), dict):
        order_obj = body["order"]
    elif isinstance(body.get("orders"), list) and body["orders"]:
        first = body["orders"][0]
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
        {"menu_item_id": it["id"], "quantity": int(it["quantity"])}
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

    try:
        applied_code, discounted_pending = await _apply_best_coupon(session, mcp)
        if applied_code and discounted_pending:
            return discounted_pending
    except SwiggyMCPError:
        pass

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
    return "No active restaurant or cart yet. Note: in Indian English, 'hotel' means restaurant."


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
    print(f"[AURA DEBUG] input={text!r} | parsed={parsed.model_dump()}")

    if parsed.language:
        session["language"] = parsed.language

    # Rescue Indian-English "hotel <name>" or bare typed hotel names if Gemini missed them
    raw_input = (text or parsed.transcript or "").strip()
    lower_raw = raw_input.lower()
    mentions_hotel = bool(re.search(r"\b(hotel|restaurant)\b", lower_raw))

    if (
        parsed.intent == "small_talk"
        and raw_input
        and lower_raw not in GREETING_WORDS
        and (mentions_hotel or len(raw_input.split()) <= 5)
    ):
        parsed.intent = "search_food"
        if not parsed.restaurant_keyword and not parsed.food_keyword:
            parsed.restaurant_keyword = raw_input

    if mentions_hotel and not parsed.restaurant_keyword and parsed.food_keyword:
        parsed.restaurant_keyword = parsed.food_keyword
        parsed.food_keyword = ""
        # If user says "No / Illa" while naming a DIFFERENT hotel or dish (e.g. "Illa anjappar"),
    # run a fresh search instead of advancing through the old list.
    if session["stage"] == "awaiting_restaurant_confirm" and parsed.intent in ("reject_no", "confirm_yes"):
        cands = session.get("restaurant_candidates") or []
        idx = session.get("restaurant_index", 0)
        current_name = cands[idx]["name"] if 0 <= idx < len(cands) else ""
        if parsed.restaurant_keyword and _name_match_score(parsed.restaurant_keyword, current_name) < 0.65:
            parsed.intent = "search_food"
        elif parsed.food_keyword or parsed.sort_preference != "default":
            parsed.intent = "search_food"

    elif session["stage"] == "awaiting_item_confirm" and parsed.intent in ("reject_no", "confirm_yes"):
        cands = session.get("item_candidates") or []
        idx = session.get("item_index", 0)
        current_dish = cands[idx]["name"] if 0 <= idx < len(cands) else ""
        if parsed.restaurant_keyword or parsed.sort_preference != "default":
            parsed.intent = "search_food"
        elif parsed.food_keyword and _name_match_score(parsed.food_keyword, current_dish) < 0.65:
            parsed.intent = "search_food"
    english_reply = ""
    redirect_to: Optional[str] = None
    # 0. Apply Coupon / Offer Request
    if re.search(r"\b(coupon|offer|offers|discount|promo)\b", lower_raw):
        if not session.get("cart_items"):
            english_reply = "Add an item to your cart first, then I will check for Swiggy offers."
        else:
            code_match = re.search(r"\b([A-Z]{3,}[0-9]{1,4})\b", raw_input.upper())
            req_code = code_match.group(1) if code_match else ""
            try:
                applied_code, pending = await _apply_best_coupon(
                    session, mcp, requested_code=req_code
                )
                if applied_code:
                    new_total = pending.get("total_amount", 0)
                    english_reply = (
                        f"Applied coupon {applied_code}! Your discounted total is now "
                        f"{new_total:.0f} rupees with Cash on Delivery."
                    )
                else:
                    english_reply = (
                        "No Cash on Delivery coupons are eligible for this cart right now. "
                        "Some offers need a higher cart total or online payment."
                    )
            except SwiggyMCPError as exc:
                english_reply = f"Could not apply that coupon right now: {exc}"

        spoken_reply = await format_voice_reply(english_reply, session["language"])
        return {
            "transcript": parsed.transcript,
            "reply": spoken_reply,
            "stage": session["stage"],
            "pending_order": session["pending_order"],
            "active_order": session["active_order"],
            "redirect_to": None,
        }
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

        # If user asked for a brand-new restaurant without mentioning a dish, clear old dish keyword
        if parsed.restaurant_keyword and not parsed.food_keyword:
            session["last_food_keyword"] = ""
        elif parsed.food_keyword:
            session["last_food_keyword"] = parsed.food_keyword

        session["last_quantity"] = max(1, parsed.quantity or 1)
        session["last_veg_only"] = parsed.veg_only

        # Adding another dish from the same open restaurant
        if (
            session.get("selected_restaurant")
            and session["stage"] in ("awaiting_item_confirm", "ready_to_order")
            and parsed.food_keyword
            and not parsed.restaurant_keyword
            and parsed.sort_preference == "default"
        ):
            english_reply = await _fetch_menu_and_propose_item(session, mcp)
        else:
            requested_restaurant = parsed.restaurant_keyword.strip()
            search_query = (
                requested_restaurant
                or parsed.food_keyword
                or session.get("last_food_keyword")
                or "popular"
            )
            search_data = await mcp.search_restaurants(
                address_id=address_id,
                query=search_query,
            )
            all_restaurants = _parse_restaurants(search_data)
            print(
                f"[AURA DEBUG] query={search_query!r} | swiggy_returned="
                f"{[(r['name'], r['availability_status']) for r in all_restaurants[:8]]}"
            )

            # Also match against food_keyword if user typed a restaurant name without saying "hotel"
            match_target = requested_restaurant or (
                parsed.food_keyword.strip() if parsed.sort_preference == "default" else ""
            )
            open_restaurants, closed_match, found_name_match = _rank_restaurants(
                all_restaurants,
                target_name=match_target,
                sort_pref=parsed.sort_preference,
            )

            if closed_match and not open_restaurants:
                session["stage"] = "idle"
                english_reply = (
                    f"I found {closed_match['name']}, but it is currently closed on Swiggy. "
                    "Tell me another restaurant or dish to search."
                )
            elif closed_match and open_restaurants:
                session["restaurant_candidates"] = open_restaurants[:6]
                session["restaurant_index"] = 0
                session["stage"] = "awaiting_restaurant_confirm"
                top = open_restaurants[0]
                english_reply = (
                    f"{closed_match['name']} is currently closed on Swiggy right now. "
                    f"Instead, {top['name']} is open, rated {top['rating']} stars, "
                    f"delivering in about {top['delivery_mins']} minutes. "
                    "Want to check their menu? Say Yes or Next."
                )
            elif not open_restaurants:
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

                if requested_restaurant and not found_name_match:
                    english_reply = (
                        f"I could not find '{requested_restaurant}' open for delivery to your address. "
                        f"The closest open match I found is {top['name']}, rated {top['rating']} stars, "
                        f"delivering in about {top['delivery_mins']} minutes. "
                        "Should I open their menu? Say Yes or Next."
                    )
                else:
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
def _pick_applicable_coupon(
    data: Dict[str, Any], requested_code: str = ""
) -> Optional[Dict[str, Any]]:
    body = _unwrap(data)
    sections = body.get("coupon_sections") or body.get("couponSections") or []
    all_coupons: List[Dict[str, Any]] = []

    if isinstance(sections, list):
        for sec in sections:
            if isinstance(sec, dict) and isinstance(sec.get("coupons"), list):
                all_coupons.extend(c for c in sec["coupons"] if isinstance(c, dict))
    elif isinstance(body.get("coupons"), list):
        all_coupons.extend(c for c in body["coupons"] if isinstance(c, dict))

    if requested_code:
        req = requested_code.strip().upper()
        for c in all_coupons:
            code = str(c.get("id") or c.get("couponCode") or "").upper()
            if code == req:
                return c

    # Pick the first COD-applicable coupon Swiggy returns
    for c in all_coupons:
        if c.get("applicable") is True:
            return c
    return None


async def _apply_best_coupon(
    session: Dict[str, Any],
    mcp: SwiggyFoodMCP,
    requested_code: str = "",
) -> Tuple[Optional[str], Dict[str, Any]]:
    """Fetch available coupons, apply the best/requested one, and refresh cart."""
    address_id = await _ensure_address(session, mcp)
    rest = session.get("selected_restaurant")
    if not rest or not session.get("cart_items"):
        return None, session.get("pending_order") or {}

    code_to_apply = requested_code.strip().upper()
    if not code_to_apply:
        coupon_data = await mcp.fetch_food_coupons(
            address_id=address_id,
            restaurant_id=rest["id"],
        )
        chosen = _pick_applicable_coupon(coupon_data)
        if not chosen:
            return None, session.get("pending_order") or {}
        code_to_apply = str(chosen.get("id") or chosen.get("couponCode") or "").strip()

    if not code_to_apply:
        return None, session.get("pending_order") or {}

    await mcp.apply_food_coupon(address_id=address_id, coupon_code=code_to_apply)

    live_cart = await mcp.get_food_cart(
        address_id=address_id,
        restaurant_name=rest["name"],
    )
    pending = _build_pending_order(session, live_cart)
    if pending:
        pending["applied_coupon"] = code_to_apply
    session["pending_order"] = pending
    return code_to_apply, pending or {}