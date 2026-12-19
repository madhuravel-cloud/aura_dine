import json
from typing import Any, Dict, List, Optional

import httpx

SWIGGY_MCP_URL = "https://mcp.swiggy.com/food"


class SwiggyMCPError(Exception):
    """Raised when a Swiggy MCP call fails."""


class SwiggyAuthError(SwiggyMCPError):
    """Raised when the user's Swiggy OAuth token is expired or invalid."""


class SwiggyFoodMCP:
    """Hardcoded Python wrapper for Swiggy Food MCP tools."""

    def __init__(self, access_token: str) -> None:
        self.access_token = access_token
        self.session_id: Optional[str] = None
        self._req_id = 0
        self._initialized = False

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def _parse_http_body(self, resp: httpx.Response) -> Dict[str, Any]:
        content_type = resp.headers.get("content-type", "")
        if "text/event-stream" in content_type:
            last_payload: Dict[str, Any] = {}
            for raw_line in resp.text.splitlines():
                line = raw_line.strip()
                if line.startswith("data:"):
                    chunk = line[5:].strip()
                    if chunk and chunk != "[DONE]":
                        try:
                            last_payload = json.loads(chunk)
                        except json.JSONDecodeError:
                            continue
            return last_payload

        if not resp.text.strip():
            return {}
        return resp.json()

    def _extract_tool_data(self, result: Dict[str, Any]) -> Dict[str, Any]:
        """Read structuredContent first, falling back to JSON inside content[0].text."""
        if result.get("isError"):
            content = result.get("content") or []
            err_msg = content[0].get("text") if content else "Swiggy tool returned an error."
            raise SwiggyMCPError(str(err_msg))

        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            if structured.get("success") is False:
                err = structured.get("error", {})
                raise SwiggyMCPError(err.get("message", "Swiggy tool error"))
            return structured.get("data", structured)

        content = result.get("content") or []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                raw_text = block.get("text", "").strip()
                if not raw_text:
                    continue
                try:
                    parsed = json.loads(raw_text)
                    if isinstance(parsed, dict):
                        if parsed.get("success") is False:
                            err = parsed.get("error", {})
                            raise SwiggyMCPError(err.get("message", "Swiggy tool error"))
                        return parsed.get("data", parsed)
                    return {"items": parsed}
                except json.JSONDecodeError:
                    return {"text": raw_text}

        return result

    async def _rpc(
        self,
        client: httpx.AsyncClient,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        is_notification: bool = False,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if not is_notification:
            self._req_id += 1
            body["id"] = self._req_id
        if params is not None:
            body["params"] = params

        resp = await client.post(
            SWIGGY_MCP_URL,
            headers=self._headers(),
            json=body,
            timeout=35.0,
        )

        if resp.status_code == 401:
            raise SwiggyAuthError(
                "Swiggy session expired. Tap your avatar to sign in again."
            )
        resp.raise_for_status()

        sid = resp.headers.get("mcp-session-id")
        if sid:
            self.session_id = sid

        if is_notification:
            return {}

        envelope = self._parse_http_body(resp)
        if "error" in envelope:
            err = envelope["error"]
            if isinstance(err, dict) and err.get("code") == -32001:
                raise SwiggyAuthError("Swiggy authentication expired.")
            raise SwiggyMCPError(f"Swiggy MCP error: {err}")

        return envelope.get("result", envelope)

    async def _ensure_initialized(self, client: httpx.AsyncClient) -> None:
        if self._initialized:
            return
        await self._rpc(
            client,
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "aura-dine", "version": "1.0.0"},
            },
        )
        await self._rpc(client, "notifications/initialized", is_notification=True)
        self._initialized = True

    async def _call(
        self, client: httpx.AsyncClient, tool_name: str, arguments: Dict[str, Any]
    ) -> Dict[str, Any]:
        await self._ensure_initialized(client)
        result = await self._rpc(
            client,
            "tools/call",
            {"name": tool_name, "arguments": arguments},
        )
        return self._extract_tool_data(result)

    # ------------------------------------------------------------------
    # Hardcoded Swiggy Food MCP Functions
    # ------------------------------------------------------------------

    async def get_addresses(self) -> Dict[str, Any]:
        """Fetch user's saved delivery addresses and default address ID."""
        async with httpx.AsyncClient() as client:
            return await self._call(client, "get_addresses", {})

    async def search_restaurants(
        self, address_id: str, query: str
    ) -> Dict[str, Any]:
        """Search restaurants delivering to address_id for a food/restaurant keyword."""
        async with httpx.AsyncClient() as client:
            return await self._call(
                client,
                "search_restaurants",
                {"addressId": address_id, "query": query},
            )

    async def search_menu(
        self,
        address_id: str,
        query: str,
        restaurant_id: Optional[str] = None,
        veg_only: bool = False,
    ) -> Dict[str, Any]:
        """Search dishes across Swiggy or scoped to one restaurant."""
        args: Dict[str, Any] = {
            "addressId": address_id,
            "query": query,
            "vegFilter": 1 if veg_only else 0,
        }
        if restaurant_id:
            args["restaurantId"] = restaurant_id
        async with httpx.AsyncClient() as client:
            return await self._call(client, "search_menu", args)

    async def get_restaurant_menu(
        self, address_id: str, restaurant_id: str
    ) -> Dict[str, Any]:
        """Fetch a restaurant's menu categories and in-stock items."""
        async with httpx.AsyncClient() as client:
            return await self._call(
                client,
                "get_restaurant_menu",
                {"addressId": address_id, "restaurantId": restaurant_id},
            )

    async def update_food_cart(
        self,
        address_id: str,
        restaurant_id: str,
        restaurant_name: str,
        cart_items: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Add or update items in the Swiggy Food cart."""
        async with httpx.AsyncClient() as client:
            return await self._call(
                client,
                "update_food_cart",
                {
                    "addressId": address_id,
                    "restaurantId": restaurant_id,
                    "restaurantName": restaurant_name,
                    "cartItems": cart_items,
                },
            )

    async def get_food_cart(
        self, address_id: str, restaurant_name: str
    ) -> Dict[str, Any]:
        """Read live Swiggy Food cart items and payable total."""
        async with httpx.AsyncClient() as client:
            return await self._call(
                client,
                "get_food_cart",
                {"addressId": address_id, "restaurantName": restaurant_name},
            )

    async def flush_food_cart(self) -> Dict[str, Any]:
        """Clear the user's current Swiggy Food cart."""
        async with httpx.AsyncClient() as client:
            return await self._call(client, "flush_food_cart", {})

    async def place_food_order(
        self, address_id: str, payment_method: str = "Cash"
    ) -> Dict[str, Any]:
        """Place the final Cash on Delivery order (NON-IDEMPOTENT: never blind-retry)."""
        async with httpx.AsyncClient() as client:
            return await self._call(
                client,
                "place_food_order",
                {"addressId": address_id, "paymentMethod": payment_method},
            )

    async def track_food_order(
        self, order_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Fetch live delivery status, ETA, and progress for an active order."""
        args: Dict[str, Any] = {}
        if order_id:
            args["orderId"] = order_id
        async with httpx.AsyncClient() as client:
            return await self._call(client, "track_food_order", args)

    async def get_food_orders(self) -> Dict[str, Any]:
        """Fetch active and recent food orders (useful fallback for order IDs)."""
        async with httpx.AsyncClient() as client:
            return await self._call(client, "get_food_orders", {})
            async def fetch_food_coupons(
            self, address_id: str, restaurant_id: str
        ) -> Dict[str, Any]:
                return await self._call_tool(
                "fetch_food_coupons",
                {
                    "addressId": address_id,
                    "restaurantId": restaurant_id,
                },
            )

    async def apply_food_coupon(
            self, address_id: str, coupon_code: str
        ) -> Dict[str, Any]:
            return await self._call_tool(
                "apply_food_coupon",
                {
                    "addressId": address_id,
                    "couponCode": coupon_code,
                },
            )
    