#!/usr/bin/env python3
"""
Quick diagnostics for environment variables and API connectivity.
"""
from __future__ import annotations
import os
import sys
import json
import requests
from dotenv import load_dotenv


def main() -> int:
    if os.path.exists("api_keys.env"):
        load_dotenv("api_keys.env", override=True)
    else:
        load_dotenv()

    openai_present = bool(os.getenv("OPENAI_API_KEY"))
    news_present = bool(os.getenv("NEWS_API_KEY"))
    fmp_present = bool(os.getenv("FMP_API_KEY"))

    print(f"OPENAI_API_KEY present: {openai_present}")
    print(f"NEWS_API_KEY present:   {news_present}")
    print(f"FMP_API_KEY present:    {fmp_present}")

    # Test FMP API
    try:
        if fmp_present:
            resp = requests.get(
                "https://financialmodelingprep.com/api/v3/stock-screener",
                params={"limit": 1, "apikey": os.getenv("FMP_API_KEY")},
                timeout=15,
            )
            print(f"FMP status: {resp.status_code}")
            if resp.ok:
                print("FMP OK: Received data sample")
            else:
                print(f"FMP error body: {resp.text[:200]}")
        else:
            print("FMP test skipped - key missing")
    except Exception as e:
        print(f"FMP test error: {e}")

    # Test minimal OpenAI call
    try:
        if openai_present:
            from openai import OpenAI

            client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
            response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "You are a helpful assistant."},
                    {"role": "user", "content": "Say OK"},
                ],
                max_completion_tokens=5,
            )
            content = response.choices[0].message.content
            print(f"OpenAI minimal call OK: {bool(content)}; sample: {repr((content or '')[:20])}")
        else:
            print("OpenAI test skipped - key missing")
    except Exception as e:
        print(f"OpenAI test error: {e}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())


