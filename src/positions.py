import requests
from typing import List, Dict, Any, Optional

BASE_URL = "https://data-api.polymarket.com"


def _normalize_position_row(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Normalize Polymarket Data API v2 snake_case fields to legacy camelCase keys."""
    if not isinstance(row, dict):
        return None
    asset = row.get("asset") or row.get("token_id")
    if not asset:
        return None
    size_raw = row.get("size") if row.get("size") is not None else row.get("current_size", 0)
    avg_px_raw = row.get("avgPrice") if row.get("avgPrice") is not None else row.get("avg_price", 0)
    realized_raw = row.get("realizedPnl") if row.get("realizedPnl") is not None else row.get("realized_pnl", 0)
    size_val = float(size_raw or 0)
    if size_val <= 0:
        return None
    normalized = dict(row)
    normalized["asset"] = str(asset)
    normalized["size"] = size_val
    normalized["avgPrice"] = float(avg_px_raw or 0)
    normalized["realizedPnl"] = float(realized_raw or 0)
    normalized["conditionId"] = row.get("conditionId") or row.get("condition_id")
    return normalized


def get_user_positions(wallet_address: str) -> Optional[List[Dict[str, Any]]]:
    """
    Fetches the current open positions for a given wallet address from Polymarket Data API v2.
    """
    url = f"{BASE_URL}/v2/positions"
    positions: List[Dict[str, Any]] = []
    cursor: Optional[str] = None

    try:
        while True:
            params: Dict[str, Any] = {"user": wallet_address, "limit": 500}
            if cursor:
                params["cursor"] = cursor
            response = requests.get(
                url,
                params=params,
                headers={"Accept": "application/json", "User-Agent": "Polymarket-Copy-Trader/1.1"},
                timeout=15,
            )
            response.raise_for_status()
            payload = response.json()

            raw_rows = payload.get("data", []) if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
            for item in raw_rows:
                norm = _normalize_position_row(item)
                if norm is not None:
                    positions.append(norm)

            pagination = payload.get("pagination") if isinstance(payload, dict) else None
            has_more = bool(pagination.get("has_more")) if isinstance(pagination, dict) else False
            next_cursor = pagination.get("next_cursor") if isinstance(pagination, dict) else None
            if not has_more or not next_cursor or next_cursor == cursor:
                break
            cursor = str(next_cursor)

        return positions
    except Exception as e:
        print(f"Error fetching positions for {wallet_address}: {e}")
        return None

def detect_order_changes(
    positions_tn: List[Dict[str, Any]], 
    positions_tn_plus_1: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """
    Compares two lists of positions to detect executed orders.
    """
    map_tn = {p['asset']: p for p in positions_tn}
    map_tn_plus_1 = {p['asset']: p for p in positions_tn_plus_1}
    
    all_assets = set(map_tn.keys()) | set(map_tn_plus_1.keys())
    orders = []

    for asset in all_assets:
        p_tn = map_tn.get(asset)
        p_tn_plus_1 = map_tn_plus_1.get(asset)

        # New Position (Buy)
        if p_tn is None and p_tn_plus_1 is not None:
            orders.append({
                'asset': asset,
                'type': 'BUY',
                'size': p_tn_plus_1['size'],
                'price': p_tn_plus_1['avgPrice'],
                'title': p_tn_plus_1.get('title'),
                'outcome': p_tn_plus_1.get('outcome'),
                'conditionId': p_tn_plus_1.get('conditionId'),
                'slug': p_tn_plus_1.get('slug')
            })
        
        # Position Completely Sold (Sell)
        elif p_tn is not None and p_tn_plus_1 is None:
            orders.append({
                'asset': asset,
                'type': 'SELL',
                'size': p_tn['size'],
                'price': None, 
                'title': p_tn.get('title'),
                'outcome': p_tn.get('outcome'),
                'conditionId': p_tn.get('conditionId'),
                'slug': p_tn.get('slug')
            })

        # Position Size Changed
        elif p_tn is not None and p_tn_plus_1 is not None:
            size_diff = float(p_tn_plus_1['size']) - float(p_tn['size'])
            
            if abs(size_diff) < 1e-9:
                continue

            order = {
                'asset': asset,
                'title': p_tn_plus_1.get('title'),
                'outcome': p_tn_plus_1.get('outcome'),
                'conditionId': p_tn_plus_1.get('conditionId'),
                'slug': p_tn_plus_1.get('slug')
            }

            if size_diff > 0:
                # Buy Order: Calculate effective price from average price changes
                cost_tn_plus_1 = float(p_tn_plus_1['size']) * float(p_tn_plus_1['avgPrice'])
                cost_tn = float(p_tn['size']) * float(p_tn['avgPrice'])
                exec_price = (cost_tn_plus_1 - cost_tn) / size_diff
                
                order.update({
                    'type': 'BUY',
                    'size': size_diff,
                    'price': exec_price
                })
            else:
                # Sell Order: Calculate effective price from realized PnL changes
                size_sold = -size_diff
                pnl_diff = float(p_tn_plus_1.get('realizedPnl', 0)) - float(p_tn.get('realizedPnl', 0))
                exec_price = float(p_tn['avgPrice']) + (pnl_diff / size_sold)

                order.update({
                    'type': 'SELL',
                    'size': size_sold,
                    'price': exec_price
                })
            
            orders.append(order)

    return orders
