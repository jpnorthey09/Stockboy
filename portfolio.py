"""
Portfolio management module for STOCKBOY
Provides an interactive CLI to add/remove/list holdings and save to portfolio.json
"""

from __future__ import annotations
import json
import os
from typing import Dict, Any, List

try:
    import yfinance as yf  # Optional: used to autofill company names
except Exception:  # pragma: no cover
    yf = None


def load_portfolio() -> Dict[str, Any]:
    """Load portfolio data from portfolio.json with safe defaults."""
    if os.path.exists("portfolio.json"):
        try:
            with open("portfolio.json", "r", encoding="utf-8") as f:
                data = json.load(f)
                if not isinstance(data, dict):
                    return {"stocks": [], "total_value": 0.0}
                if "stocks" not in data or not isinstance(data.get("stocks"), list):
                    data["stocks"] = []
                if "total_value" not in data:
                    data["total_value"] = 0.0
                return data
        except json.JSONDecodeError:
            return {"stocks": [], "total_value": 0.0}
    return {"stocks": [], "total_value": 0.0}


def save_portfolio(portfolio_data: Dict[str, Any]) -> None:
    """Save portfolio data to portfolio.json."""
    with open("portfolio.json", "w", encoding="utf-8") as f:
        json.dump(portfolio_data, f, indent=2)


def _recalculate_invested_total(portfolio: Dict[str, Any]) -> None:
    """Recalculate total invested amount from holdings.

    Note: This represents cost basis (quantity * purchase_price), not current market value.
    """
    total = 0.0
    for stock in portfolio.get("stocks", []):
        try:
            qty = float(stock.get("quantity", 0) or 0)
            price = float(stock.get("purchase_price", 0) or 0)
        except Exception:
            qty, price = 0.0, 0.0
        total += qty * price
    portfolio["total_value"] = round(total, 2)


def _prompt_nonempty(prompt_text: str) -> str:
    while True:
        value = input(prompt_text).strip()
        if value:
            return value
        print("Please enter a value.")


def _prompt_float(prompt_text: str, min_value: float | None = None) -> float:
    while True:
        raw = input(prompt_text).strip()
        try:
            val = float(raw)
            if min_value is not None and val < min_value:
                print(f"Value must be >= {min_value}.")
                continue
            return val
        except ValueError:
            print("Please enter a valid number.")


def _lookup_company_name(ticker: str) -> str:
    if yf is None:
        return ""
    try:
        tk = yf.Ticker(ticker.upper())
        info = getattr(tk, "info", None) or {}
        name = info.get("longName") or info.get("shortName") or ""
        return name
    except Exception:
        return ""


def _list_holdings(portfolio: Dict[str, Any]) -> None:
    stocks: List[Dict[str, Any]] = portfolio.get("stocks", [])
    if not stocks:
        print("\nNo holdings yet.")
        return
    print("\nCurrent holdings:")
    print("-" * 60)
    for i, s in enumerate(stocks, 1):
        print(
            f"{i}. {s.get('ticker','?'):>6}  | {s.get('company_name','N/A')[:35]:35} | "
            f"Qty: {s.get('quantity',0)} | Cost: ${s.get('purchase_price',0):,.2f}"
        )
    print("-" * 60)
    print(f"Total invested (cost basis): ${portfolio.get('total_value',0.0):,.2f}")


def _add_holding(portfolio: Dict[str, Any]) -> None:
    ticker = _prompt_nonempty("Enter ticker (e.g., AAPL): ").upper()
    company = _lookup_company_name(ticker)
    if not company:
        # Allow user to provide name if lookup fails
        company = input("Company name (optional): ").strip() or ticker
    quantity = _prompt_float("Quantity owned: ", min_value=0.0)
    price = _prompt_float("Purchase price per share: $", min_value=0.0)

    holding = {
        "ticker": ticker,
        "company_name": company,
        "quantity": quantity,
        "purchase_price": price,
    }
    portfolio.setdefault("stocks", []).append(holding)
    _recalculate_invested_total(portfolio)
    save_portfolio(portfolio)
    print("Added holding and saved portfolio.")


def _remove_holding(portfolio: Dict[str, Any]) -> None:
    stocks: List[Dict[str, Any]] = portfolio.get("stocks", [])
    if not stocks:
        print("No holdings to remove.")
        return
    _list_holdings(portfolio)
    idx = _prompt_float("Enter number to remove (0 to cancel): ", min_value=0.0)
    idx_int = int(idx)
    if idx_int == 0:
        print("Cancelled.")
        return
    if 1 <= idx_int <= len(stocks):
        removed = stocks.pop(idx_int - 1)
        _recalculate_invested_total(portfolio)
        save_portfolio(portfolio)
        print(f"Removed {removed.get('ticker','?')}.")
    else:
        print("Invalid selection.")


def run_portfolio_setup() -> None:
    """Interactive portfolio manager. Loops until user chooses to exit."""
    portfolio = load_portfolio()

    if not portfolio:
        portfolio = {"stocks": [], "total_value": 0.0}
        save_portfolio(portfolio)

    while True:
        print("\n" + "=" * 60)
        print("PORTFOLIO MANAGEMENT")
        print("=" * 60)
        print(f"Holdings: {len(portfolio.get('stocks', []))} | Cost basis: ${portfolio.get('total_value', 0.0):,.2f}")
        print("\nChoose an option:")
        print("  1) List holdings")
        print("  2) Add holding")
        print("  3) Remove holding")
        print("  4) Save & exit to main menu")

        choice = input("Enter choice (1-4): ").strip()
        if choice == "1":
            _list_holdings(portfolio)
        elif choice == "2":
            _add_holding(portfolio)
        elif choice == "3":
            _remove_holding(portfolio)
        elif choice == "4":
            # Ensure totals are accurate before exit
            _recalculate_invested_total(portfolio)
            save_portfolio(portfolio)
            print("Portfolio saved. Returning to main menu...")
            break
        else:
            print("Please enter a valid option (1-4).")
