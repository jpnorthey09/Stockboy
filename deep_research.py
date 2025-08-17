import os
import yfinance as yf
from openai import OpenAI
from dotenv import load_dotenv
from rich.console import Console
from rich.prompt import Prompt
from rich.live import Live
from rich.spinner import Spinner
import time
import json

import datetime
import pandas as pd
import sys

import numpy as np

# Load environment variables (prefer api_keys.env)
if os.path.exists("api_keys.env"):
    load_dotenv("api_keys.env", override=True)
else:
    load_dotenv()

class DeepResearchTool:
    def __init__(self):
        # Initialize console first (used for error messages)
        self.console = Console(highlight=False, markup=False)

        self.api_key = os.getenv('OPENAI_API_KEY')
        if not self.api_key:
            self.console.print("ERROR: OPENAI_API_KEY not found. Make sure it is set in api_keys.env or .env")
            raise RuntimeError("Missing OPENAI_API_KEY")

        self.client = OpenAI(api_key=self.api_key)
        self.commentary_model = "gpt-4o-mini"
        # Use a valid chat.completions model for final report as well
        self.final_report_model = "gpt-4o-mini"
        self.analysis_log = []  # Track complete analysis history

    def log_analysis_step(self, step_title: str, data: str, commentary: str = None):
        """Add a step to the analysis log."""
        log_entry = f"\n{'='*80}\n{step_title}\n{'='*80}\n\n{data}\n"
        if commentary:
            log_entry += f"\n--- ANALYST COMMENTARY ---\n{commentary}\n"
        self.analysis_log.append(log_entry)

    def save_analysis_log(self, ticker_symbol: str):
        """Save the complete analysis log to a text file."""
        try:
            logs_dir = "logs"
            os.makedirs(logs_dir, exist_ok=True)
            timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            filename = os.path.join(logs_dir, f"{ticker_symbol}_analysis_log_{timestamp}.txt")
            
            # Combine all log entries
            full_log = f"DEEP STOCK RESEARCH ANALYSIS LOG\n"
            full_log += f"Ticker: {ticker_symbol}\n"
            full_log += f"Analysis Date: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            full_log += f"{'='*80}\n"
            full_log += "\n".join(self.analysis_log)
            
            with open(filename, 'w', encoding='utf-8') as f:
                f.write(full_log)
            self.console.print(f"✔ Analysis log saved to: {os.path.abspath(filename)}")
        except Exception as e:
            self.console.print(f"Error saving analysis log: {e}")

    def stream_data(self, data_str: str, panel_title: str):
        """Displays data with a title - simplified to avoid streaming issues."""
        self.console.print(f"\n{panel_title}")
        
        # Safety check - limit output to prevent runaway displays
        if len(data_str) > 10000:
            data_str = data_str[:10000] + "\n... (truncated for display)"
        
        # Just print the data directly to avoid streaming issues
        self.console.print(data_str)
        time.sleep(0.5)  # Brief pause for readability

    def get_live_commentary(self, prompt: str, panel_title: str):
        """Gets live commentary from the smaller AI model and streams it."""
        self.console.print(f"\n{panel_title}")
        full_commentary = ""
        try:
            stream = self.client.chat.completions.create(
                model=self.commentary_model,
                messages=[{"role": "system", "content": "You are a financial analyst providing brief, real-time thoughts on stock data. Be concise, insightful, and focus on the provided data."},
                          {"role": "user", "content": prompt}],
                temperature=0.5,
                stream=True
            )
            
            # Stream the response character by character
            for chunk in stream:
                if chunk.choices[0].delta.content is not None:
                    content = chunk.choices[0].delta.content
                    full_commentary += content
                    print(content, end='', flush=True)
                    time.sleep(0.02)  # Small delay for streaming effect
            
            print()  # New line after streaming
            return full_commentary
        except Exception as e:
            error_message = f"Error getting live commentary: {e}"
            self.console.print(f"{error_message}")
            return error_message

    def generate_final_report(self, full_context: str, ticker_symbol: str):
        """Generates, streams, and saves the final, structured report."""
        self.console.print("Synthesizing all data into a final comprehensive report...")
        final_prompt = f'''
        You are a senior investment analyst. Your task is to synthesize the provided data and preliminary commentary into a comprehensive, well-structured investment report for a retail investor. Follow the structure below precisely.

        **REPORT STRUCTURE:**

        **1. Business Understanding and Industry Analysis:**
           - What the company does, its business model, and primary revenue sources.
           - Its position within the industry, competitive landscape, and market dynamics.
           - Mention any competitive advantages (economic moats) if apparent from the data.

        **2. Financial Statement Analysis:**
           - **Income Statement:** Analyze revenue trends, profit margins, and earnings growth over the last few years.
           - **Balance Sheet:** Evaluate debt levels (debt-to-equity), and comment on management's effectiveness (Return on Equity).
           - **Cash Flow:** Analyze operating cash flow and, most importantly, Free Cash Flow. Assess the quality of earnings by comparing net income to cash flow.

        **3. Key Financial Ratios:**
           - Analyze the provided financial ratios (margins, ROE, ROA, etc.).
           - Explain what these ratios indicate about the company's profitability, efficiency, and financial health.

        **4. Dividends & Buybacks:**
           - Analyze the company's dividend history, growth, and payout ratio.
           - Discuss the share buyback/dilution trend and what it implies for shareholders.

        **5. Peer Benchmarking:**
           - Compare the target company's valuation multiples, ROE, and debt-to-equity against its peers.
           - Discuss whether the company is trading at a premium or discount and why.

        **6. Consensus & Price Targets:**
           - Summarize the analyst consensus for future EPS/revenue and the 12-month price target.
           - What does this suggest about market expectations?

        **7. Intrinsic Valuation Models (DCF & PEG):**
           - Explain the results of the DCF analysis and the sensitivity table.
           - Discuss the PEG ratio and what it suggests about the stock's valuation relative to its growth.

        **8. Technical Analysis:**
           - Analyze the provided technical indicators (moving averages, RSI, MACD).
           - What do the technicals suggest about the current stock price momentum?

        **9. Risk & Scenario Analysis:**
           - Summarize the key risks highlighted in the traffic-light table.
           - Discuss the potential outcomes in the bear, base, and bull scenarios.

        **10. ESG, Controversies & Governance:**
            - Analyze the ESG scores and any recent controversies.
            - Comment on board independence and CEO compensation.

        **11. Insider & Institutional Trading:**
            - Analyze recent insider trading activity and institutional ownership trends.
            - What do these trends suggest about confidence in the company's future?

        **12. Liquidity & Event Calendar:**
            - Discuss the stock's liquidity based on trading volume and bid-ask spread.
            - Highlight any upcoming catalysts or events that could impact the stock price.

        **13. Conclusion & Investor Profile:**
            - Provide a clear conclusion on whether the stock is a worthwhile investment.
            - Summarize the key risks and potential rewards.
            - Suggest what type of investor (e.g., growth, value, income) might be interested in this stock and why.

        **14. Data Sources & Disclaimer:**
            - Include the provided disclaimer.

        Keep the formatting clean but simple (e.g., headers, bold text, bullet points) but do not use any unneccessary symbols such as * or # or dashes for line breaks.

        ---BEGIN DATA AND COMMENTARY---
        {full_context}
        ---END DATA AND COMMENTARY---

        Now, generate the final, structured investment report.
        '''
        self.console.print("\nFinal Investment Report")
        final_report_content = ""
        try:
            stream = self.client.chat.completions.create(
                model=self.final_report_model,
                messages=[{"role": "user", "content": final_prompt}],
                stream=True
            )
            
            # Stream the final report character by character
            for chunk in stream:
                if chunk.choices[0].delta.content is not None:
                    content = chunk.choices[0].delta.content
                    final_report_content += content
                    print(content, end='', flush=True)
                    time.sleep(0.02)  # Small delay for streaming effect
            
            print()  # New line after streaming
        except Exception as e:
            self.console.print(f"Error generating final report: {e}")
            return

        # Save the report to a file
        try:
            reports_dir = "reports"
            os.makedirs(reports_dir, exist_ok=True)
            datestamp = datetime.date.today().strftime("%Y-%m-%d")
            filename = os.path.join(reports_dir, f"{ticker_symbol}_research_report_{datestamp}.md")
            with open(filename, 'w', encoding='utf-8') as f:
                f.write(final_report_content)
            self.console.print(f"✔ Report saved successfully to: {os.path.abspath(filename)}")
        except Exception as e:
            self.console.print(f"Error saving report: {e}")
            
        # Log the final report
        self.log_analysis_step("FINAL INVESTMENT REPORT", final_report_content)
        
        # Save the complete analysis log
        self.save_analysis_log(ticker_symbol)
        try:
            input("\nPress ENTER to return to the main menu...")
        except Exception:
            pass

    def format_financial_statement(self, statement_df, title):
        """Formats a financial statement dataframe into a display string and a markdown string."""
        if statement_df is None or statement_df.empty:
            return f"Could not retrieve {title} data.", ""
        
        # Debug info about data size
        original_rows = len(statement_df)
        
        # Create a copy to avoid modifying original data
        df = statement_df.copy()
        df.index.name = 'Metric'
        df = df.iloc[:, ::-1]
        
        # Remove duplicate rows to prevent repetitive output
        df = df.drop_duplicates()
        after_dedup = len(df)
        
        # If we removed a lot of duplicates, show a warning
        if original_rows > 50 and after_dedup < original_rows * 0.5:
            print(f"Warning: {title} had {original_rows} rows, reduced to {after_dedup} after removing duplicates")
        
        # Limit to prevent runaway output - max 20 rows
        df = df.head(20)
        
        # Format financial values
        for col in df.columns:
            df[col] = df[col].apply(lambda x: f"{x/1_000_000:.2f}M" if pd.notnull(x) and isinstance(x, (int, float)) else "N/A")
        
        # Limit display to prevent excessive output
        display_df = df.head(10)
        markdown_df = df.head(15)
        
        # Create strings with size limits
        display_string = display_df.to_string()
        markdown_string = markdown_df.to_markdown()
        
        # Safety check - limit output size to prevent runaway displays
        if len(display_string) > 5000:
            display_string = display_string[:5000] + "\n... (truncated due to size)"
        if len(markdown_string) > 7500:
            markdown_string = markdown_string[:7500] + "\n... (truncated due to size)"
            
        return display_string, markdown_string

    def get_key_financial_ratios(self, ticker):
        """Calculates and formats key financial ratios."""
        try:
            info = ticker.info
            financials = ticker.financials
            balance_sheet = ticker.balance_sheet
            cash_flow = ticker.cashflow

            # Profitability Ratios
            gross_margin = info.get('grossMargins', 'N/A')
            operating_margin = info.get('operatingMargins', 'N/A')
            net_margin = info.get('profitMargins', 'N/A')
            roe = info.get('returnOnEquity', 'N/A')
            roa = info.get('returnOnAssets', 'N/A')

            # Liquidity Ratios
            current_ratio = info.get('currentRatio', 'N/A')
            quick_ratio = info.get('quickRatio', 'N/A')

            # Solvency Ratios
            debt_to_equity = info.get('debtToEquity', 'N/A')
            interest_coverage = info.get('interestCoverage', 'N/A')

            # Cash Flow Ratios
            fcf_yield = info.get('freeCashflow', 0) / info.get('marketCap', 1) if info.get('marketCap') else 'N/A'
            
            # Cash Conversion Cycle (CCC) - Requires more data, providing a placeholder
            ccc = "N/A (Complex calculation, requires more data)"

            ratios = {
                "Profitability": {
                    "Gross Margin": f"{gross_margin:.2%}" if isinstance(gross_margin, float) else gross_margin,
                    "Operating Margin": f"{operating_margin:.2%}" if isinstance(operating_margin, float) else operating_margin,
                    "Net Margin": f"{net_margin:.2%}" if isinstance(net_margin, float) else net_margin,
                    "Return on Equity (ROE)": f"{roe:.2%}" if isinstance(roe, float) else roe,
                    "Return on Assets (ROA)": f"{roa:.2%}" if isinstance(roa, float) else roa,
                },
                "Liquidity": {
                    "Current Ratio": f"{current_ratio:.2f}" if isinstance(current_ratio, float) else current_ratio,
                    "Quick Ratio": f"{quick_ratio:.2f}" if isinstance(quick_ratio, float) else quick_ratio,
                },
                "Solvency": {
                    "Debt-to-Equity": f"{debt_to_equity:.2f}" if isinstance(debt_to_equity, float) else debt_to_equity,
                    "Interest Coverage": interest_coverage,
                },
                "Cash Flow": {
                    "FCF Yield": f"{fcf_yield:.2%}" if isinstance(fcf_yield, float) else fcf_yield,
                    "Cash Conversion Cycle": ccc,
                }
            }
            
            # Create clean formatted display string
            display_lines = []
            for category, metrics in ratios.items():
                display_lines.append(f"\n{category}:")
                for metric, value in metrics.items():
                    display_lines.append(f"  {metric}: {value}")
            
            display_string = "\n".join(display_lines)
            markdown_string = pd.DataFrame(ratios).to_markdown()
            return display_string, markdown_string
        except Exception as e:
            return f"Error calculating key ratios: {e}", ""

    def get_dividend_and_buyback_info(self, ticker):
        """Extracts and reports dividend and share buyback information."""
        try:
            info = ticker.info
            dividends = ticker.dividends
            
            # Dividends
            ttm_dividend = info.get('trailingAnnualDividendRate', 'N/A')
            payout_ratio = info.get('payoutRatio', 'N/A')
            
            # Dividend Growth (5-year CAGR)
            if not dividends.empty and len(dividends) > 5:
                annual_dividends = dividends.resample('YE').sum()
                if len(annual_dividends) > 1:
                    cagr = (annual_dividends.iloc[-1] / annual_dividends.iloc[-5]) ** (1/5) - 1
                    dividend_cagr = f"{cagr:.2%}"
                else:
                    dividend_cagr = "N/A"
            else:
                dividend_cagr = "N/A"

            # Share Buybacks/Dilution (simplified to avoid date parsing issues)
            shares_outstanding = info.get('sharesOutstanding', 'N/A')
            shares_short = info.get('sharesShort', 'N/A')
            
            # Try to get share count trend from basic info
            try:
                # Get shares from different time periods if available
                basic_shares = ticker.get_info().get('sharesOutstanding', 'N/A')
                buyback_trend = "Data available - check historical filings for trend"
            except:
                buyback_trend = "N/A"

            # Create clean formatted display string
            display_lines = [
                "\nDividends:",
                f"  TTM Dividends: {ttm_dividend}",
                f"  5-Year Dividend CAGR: {dividend_cagr}",
                f"  Payout Ratio: {payout_ratio:.2%}" if isinstance(payout_ratio, float) else f"  Payout Ratio: {payout_ratio}",
                "\nShare Information:",
                f"  Shares Outstanding: {shares_outstanding:,.0f}" if isinstance(shares_outstanding, (int, float)) else f"  Shares Outstanding: {shares_outstanding}",
                f"  Shares Short: {shares_short:,.0f}" if isinstance(shares_short, (int, float)) else f"  Shares Short: {shares_short}",
                f"  Share Trend Analysis: {buyback_trend}"
            ]
            
            display_string = "\n".join(display_lines)
            
            # Create simplified data for markdown
            data = {
                "TTM Dividends": ttm_dividend,
                "5-Year Dividend CAGR": dividend_cagr,
                "Payout Ratio": f"{payout_ratio:.2%}" if isinstance(payout_ratio, float) else payout_ratio,
                "Shares Outstanding": f"{shares_outstanding:,.0f}" if isinstance(shares_outstanding, (int, float)) else shares_outstanding,
            }
            markdown_string = pd.Series(data).to_markdown()
            return display_string, markdown_string
        except Exception as e:
            return f"Error getting dividend/buyback info: {e}", ""

    def get_peer_benchmarking(self, ticker_symbol):
        """Identifies major peers and compares core valuation multiples."""
        # This is a simplified implementation. A real-world solution would use a more robust peer identification method.
        peers = {
            "AAPL": ["MSFT", "GOOGL", "META"],
            "MSFT": ["AAPL", "GOOGL", "ORCL"],
            "NVDA": ["AMD", "INTC", "QCOM"],
            "GOOGL": ["MSFT", "META", "AMZN"],
        }
        if ticker_symbol not in peers:
            return "Peer data not available for this stock.", ""

        peer_data = {}
        for peer_symbol in peers[ticker_symbol]:
            try:
                peer_ticker = yf.Ticker(peer_symbol)
                info = peer_ticker.info
                peer_data[peer_symbol] = {
                    "P/E": info.get('trailingPE'),
                    "EV/EBITDA": info.get('enterpriseToEbitda'),
                    "P/S": info.get('priceToSalesTrailing12Months'),
                    "ROE": info.get('returnOnEquity'),
                    "Debt/Equity": info.get('debtToEquity'),
                }
            except Exception:
                continue
        
        df = pd.DataFrame(peer_data).T
        df.index.name = "Peer"
        
        # Add target company data
        target_ticker = yf.Ticker(ticker_symbol)
        target_info = target_ticker.info
        df.loc[ticker_symbol] = {
            "P/E": target_info.get('trailingPE'),
            "EV/EBITDA": target_info.get('enterpriseToEbitda'),
            "P/S": target_info.get('priceToSalesTrailing12Months'),
            "ROE": target_info.get('returnOnEquity'),
            "Debt/Equity": target_info.get('debtToEquity'),
        }
        
        # Calculate median and premium/discount
        median_vals = df.median()
        premium_discount = (df.loc[ticker_symbol] - median_vals) / median_vals
        
        summary_df = pd.DataFrame({
            "Target": df.loc[ticker_symbol],
            "Median": median_vals,
            "Premium/Discount": premium_discount.apply(lambda x: f"{x:.2%}")
        })
        
        display_string = summary_df.to_string()
        markdown_string = summary_df.to_markdown()
        return display_string, markdown_string

    def get_analyst_consensus(self, ticker):
        """Pulls consensus next-year EPS/revenue and price targets."""
        try:
            info = ticker.info
            recommendations = ticker.recommendations
            
            consensus = {
                "Revenue (FY+1)": info.get('revenueGrowth', 'N/A'),
                "EPS (FY+1)": info.get('forwardEps', 'N/A'),
                "Price Target (12M)": info.get('targetMeanPrice', 'N/A'),
                "Recommendation": info.get('recommendationKey', 'N/A').upper(),
            }
            
            # Create clean formatted display string
            display_lines = []
            for key, value in consensus.items():
                display_lines.append(f"{key}: {value}")
            
            display_string = "\n".join(display_lines)
            markdown_string = pd.Series(consensus).to_markdown()
            return display_string, markdown_string
        except Exception as e:
            return f"Error getting analyst consensus: {e}", ""

    def perform_dcf_valuation(self, ticker):
        """Performs a basic DCF valuation and PEG ratio check."""
        # This is a highly simplified DCF model.
        try:
            info = ticker.info
            fcf = info.get('freeCashflow', 0)
            wacc = 0.08  # Assume a WACC of 8%
            growth_rate = 0.03 # Assume a perpetual growth rate of 3%
            
            if fcf > 0:
                intrinsic_value = (fcf * (1 + growth_rate)) / (wacc - growth_rate)
                market_cap = info.get('marketCap', 1)
                dcf_summary = {
                    "Intrinsic Value (FCF)": f"${intrinsic_value:,.2f}",
                    "Market Cap": f"${market_cap:,.2f}",
                    "Upside/Downside": f"{(intrinsic_value / market_cap - 1):.2%}"
                }
            else:
                dcf_summary = {"Error": "Cannot perform DCF with negative FCF."}

            peg_ratio = info.get('pegRatio', 'N/A')
            
            # Create clean formatted display string
            display_lines = ["\nDCF Analysis:"]
            if isinstance(dcf_summary, dict):
                for key, value in dcf_summary.items():
                    display_lines.append(f"  {key}: {value}")
            else:
                display_lines.append(f"  {dcf_summary}")
            
            display_lines.extend([
                "\nValuation Metrics:",
                f"  PEG Ratio: {peg_ratio}"
            ])
            
            display_string = "\n".join(display_lines)
            
            # Flatten data for markdown
            flat_data = {}
            if isinstance(dcf_summary, dict):
                flat_data.update(dcf_summary)
            else:
                flat_data["DCF Result"] = dcf_summary
            flat_data["PEG Ratio"] = peg_ratio
            
            markdown_string = pd.Series(flat_data).to_markdown()
            return display_string, markdown_string
        except Exception as e:
            return f"Error performing DCF: {e}", ""

    

    def get_risk_analysis(self, ticker):
        """Creates a traffic-light table for key risks."""
        # This is a simplified, rule-based risk assessment.
        info = ticker.info
        risks = {
            "Financial": {
                "High Debt/Equity (>1.0)": "High" if info.get('debtToEquity', 0) > 100 else "Low",
                "Negative FCF": "High" if info.get('freeCashflow', 0) < 0 else "Low",
                "Low Margins (<10%)": "Medium" if info.get('profitMargins', 0) < 0.1 else "Low",
            },
            "Execution": {
                "Declining Revenue Growth": "High" if info.get('revenueGrowth', 0) < 0 else "Low",
            },
            "Regulatory & Industry": {
                "High Competition": "Medium", # Placeholder
            }
        }
        
        # Create clean formatted display string
        display_lines = []
        for category, risk_items in risks.items():
            display_lines.append(f"\n{category} Risks:")
            for risk, level in risk_items.items():
                display_lines.append(f"  {risk}: {level}")
        
        display_string = "\n".join(display_lines)
        markdown_string = pd.DataFrame(risks).to_markdown()
        return display_string, markdown_string

    def get_esg_controversies(self, ticker):
        """Displays recent company controversies and governance details."""
        # yfinance does not provide direct controversy data. This is a placeholder.
        info = ticker.info
        governance = {
            "Board Independence": "N/A",
            "CEO Pay vs. Median": "N/A",
            "Recent Controversies": "No major controversies found (data source limited)."
        }
        
        # Create clean formatted display string
        display_lines = ["\nESG & Governance:"]
        for key, value in governance.items():
            display_lines.append(f"  {key}: {value}")
        
        display_string = "\n".join(display_lines)
        markdown_string = pd.Series(governance).to_markdown()
        return display_string, markdown_string

    def get_insider_and_institutional_trading(self, ticker):
        """Includes recent insider and institutional trading activity."""
        try:
            insider_trades = ticker.insider_transactions
            if insider_trades is not None and not insider_trades.empty:
                insider_summary = insider_trades.head().to_string()
                insider_md = insider_trades.head().to_markdown()
            else:
                insider_summary = "No insider transaction data available."
                insider_md = "No insider transaction data available."

            institutional_holders = ticker.institutional_holders
            if institutional_holders is not None and not institutional_holders.empty:
                top_holders_summary = institutional_holders.head().to_string()
                top_holders_md = institutional_holders.head().to_markdown()
            else:
                top_holders_summary = "No institutional holder data available."
                top_holders_md = "No institutional holder data available."
            
            display_string = f"""**Insider Transactions (Recent):**
{insider_summary}

**Top Institutional Holders:**
{top_holders_summary}"""
            markdown_string = f"""**Insider Transactions (Recent):**
{insider_md}

**Top Institutional Holders:**
{top_holders_md}"""
            return display_string, markdown_string
        except Exception as e:
            return f"Error getting trading data: {e}", ""

    def get_liquidity_and_event_calendar(self, ticker):
        """Displays liquidity metrics and upcoming events."""
        try:
            info = ticker.info
            
            # Handle liquidity metrics
            avg_volume = info.get('averageDailyVolume10Day', 'N/A')
            bid_price = info.get('bid', 0)
            ask_price = info.get('ask', 0)
            
            # Try to get calendar data safely
            next_earnings = "N/A"
            try:
                calendar = ticker.calendar
                if calendar is not None:
                    # Handle if calendar is a DataFrame
                    if hasattr(calendar, 'empty') and not calendar.empty:
                        next_earnings = calendar.iloc[0,0]
                    # Handle if calendar is a dict or other format
                    elif isinstance(calendar, dict) and calendar:
                        # Try to extract earnings date from dict format
                        next_earnings = list(calendar.values())[0] if calendar else "N/A"
                    # Handle if calendar is a list or other iterable
                    elif hasattr(calendar, '__iter__') and calendar:
                        next_earnings = str(calendar[0]) if len(calendar) > 0 else "N/A"
            except Exception:
                # If all calendar methods fail, try to get from info
                next_earnings = info.get('nextFiscalYearEnd', info.get('earningsDate', 'N/A'))
            
            # Create clean formatted display string
            display_lines = [
                "\nLiquidity Metrics:",
                f"  Avg. Daily Volume (10D): {avg_volume:,}" if isinstance(avg_volume, (int, float)) else f"  Avg. Daily Volume (10D): {avg_volume}",
                f"  Bid-Ask Spread: {bid_price} - {ask_price}",
                "\nUpcoming Events:",
                f"  Next Earnings Date: {next_earnings}"
            ]
            
            display_string = "\n".join(display_lines)
            
            # Create data for markdown
            flat_data = {
                "Avg. Daily Volume (10D)": f"{avg_volume:,}" if isinstance(avg_volume, (int, float)) else avg_volume,
                "Bid-Ask Spread": f"{bid_price} - {ask_price}",
                "Next Earnings Date": next_earnings
            }
            markdown_string = pd.Series(flat_data).to_markdown()
            return display_string, markdown_string
        except Exception as e:
            return f"Error getting liquidity/event data: {e}", ""

    def run(self, ticker_symbol=None):
        self.console.print(        '''
Welcome to the AI-Powered Deep Stock Research Tool
This tool performs a step-by-step analysis based on expert investment methodology.
        ''')
        if not ticker_symbol:
            ticker_symbol = Prompt.ask("Please enter a stock ticker symbol (e.g., AAPL, MSFT, NVDA)").upper()

        # Validate ticker and get company name for confirmation
        with self.console.status(f"Looking up {ticker_symbol}...", spinner="dots"):
            try:
                ticker = yf.Ticker(ticker_symbol)
                if ticker.history(period="1d").empty:
                    self.console.print(f"Invalid ticker or no data for {ticker_symbol}.")
                    return
                
                # Get company name for confirmation
                info = ticker.info
                company_name = info.get('longName', info.get('shortName', ticker_symbol))
                
            except Exception as e:
                self.console.print(f"Error fetching ticker data: {e}")
                return
        
        # Show confirmation prompt
        self.console.print(f"\n[bold]Company Found:[/bold] {company_name} ({ticker_symbol})")
        self.console.print("[yellow]⚠️  Deep research analysis will take approximately 2-4 minutes to complete.[/yellow]")
        self.console.print("This will generate a comprehensive investment report with AI analysis.\n")
        
        confirm = Prompt.ask(
            "Are you sure you want to proceed with deep research analysis?",
            choices=["y", "n", "yes", "no"],
            default="y"
        ).lower()
        
        if confirm in ["n", "no"]:
            self.console.print("Analysis cancelled. Returning to main menu.")
            return

        # Begin analysis
        self.console.print(f"\n[bold green]✅ Starting deep research analysis for {company_name}...[/bold green]")
        self.console.print("Please be patient as this comprehensive analysis will take several minutes.\n")
        
        full_context = f"DEEP RESEARCH ANALYSIS FOR: {ticker_symbol}\n\n"

        # --- Step 1: Business Understanding & Industry Analysis ---
        self.console.print("\nStep 1: Business & Industry - Analyzing Business Model and Industry")
        business_info = {
            "Company Name": info.get('longName'), "Sector": info.get('sector'), "Industry": info.get('industry'),
            "Summary": info.get('longBusinessSummary')
        }
        info_str = f"Company Name: {business_info['Company Name']}\nSector: {business_info['Sector']}\nIndustry: {business_info['Industry']}"
        self.stream_data(info_str, "Company Information")
        # Format business info cleanly for context
        business_context = f"Company: {business_info['Company Name']}\nSector: {business_info['Sector']}\nIndustry: {business_info['Industry']}\nSummary: {business_info['Summary']}"
        full_context += f"--- Business Overview ---\n{business_context}\n\n"
        commentary_prompt = f"Based on this summary for {ticker_symbol}:\n'{business_info['Summary']}'\nWhat is the company's business model, main revenue streams, and competitive position?"
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Live Thoughts")
        full_context += f"--- Analyst Commentary on Business ---\n{commentary}\n\n"
        
        # Log Step 1
        self.log_analysis_step("STEP 1: BUSINESS & INDUSTRY ANALYSIS", business_context, commentary)
        time.sleep(1)

        # --- Step 2: Financial Statement Analysis (One by One) ---
        self.console.print("\nStep 2: Financial Health - Analyzing Financial Statements")
        
        # Income Statement
        income_disp, income_md = self.format_financial_statement(ticker.financials, "Income Statement")
        self.stream_data(income_disp, "Income Statement (Last 4 Years)")
        full_context += f"--- Income Statement ---\n{income_md}\n\n"
        commentary_prompt = f"Analyze this Income Statement for {ticker_symbol}:\n{income_md}\n\nFocus on revenue trends and profit margins."
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Income Statement")
        full_context += f"--- Analyst Commentary on Income Statement ---\n{commentary}\n\n"
        
        # Log Income Statement
        self.log_analysis_step("STEP 2A: INCOME STATEMENT ANALYSIS", income_disp, commentary)
        time.sleep(1)

        # Balance Sheet
        balance_disp, balance_md = self.format_financial_statement(ticker.balance_sheet, "Balance Sheet")
        self.stream_data(balance_disp, "Balance Sheet (Last 4 Years)")
        full_context += f"--- Balance Sheet ---\n{balance_md}\n\n"
        commentary_prompt = f"Analyze this Balance Sheet for {ticker_symbol}:\n{balance_md}\n\nFocus on the company's debt levels (debt-to-equity) and asset quality."
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Balance Sheet")
        full_context += f"--- Analyst Commentary on Balance Sheet ---\n{commentary}\n\n"
        
        # Log Balance Sheet
        self.log_analysis_step("STEP 2B: BALANCE SHEET ANALYSIS", balance_disp, commentary)
        time.sleep(1)

        # Cash Flow Statement
        cash_flow_disp, cash_flow_md = self.format_financial_statement(ticker.cashflow, "Cash Flow Statement")
        self.stream_data(cash_flow_disp, "Cash Flow Statement (Last 4 Years)")
        full_context += f"--- Cash Flow Statement ---\n{cash_flow_md}\n\n"
        commentary_prompt = f"Analyze this Cash Flow statement for {ticker_symbol}:\n{cash_flow_md}\n\nAssess the quality of earnings by comparing Net Income to Free Cash Flow."
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Cash Flow")
        full_context += f"--- Analyst Commentary on Cash Flow ---\n{commentary}\n\n"
        
        # Log Cash Flow Statement
        self.log_analysis_step("STEP 2C: CASH FLOW STATEMENT ANALYSIS", cash_flow_disp, commentary)
        time.sleep(1)

        # --- Step 3: Key Financial Ratios ---
        self.console.print("\nStep 3: Key Ratios - Calculating Key Financial Ratios")
        ratios_disp, ratios_md = self.get_key_financial_ratios(ticker)
        self.stream_data(ratios_disp, "Key Financial Ratios")
        full_context += f"--- Key Financial Ratios ---\n{ratios_md}\n\n"
        commentary_prompt = f"Analyze these key financial ratios for {ticker_symbol}:\n{ratios_md}\n\nWhat do they indicate about the company's profitability, efficiency, and financial health?"
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Ratios")
        full_context += f"--- Analyst Commentary on Ratios ---\n{commentary}\n\n"
        
        # Log Key Ratios
        self.log_analysis_step("STEP 3: KEY FINANCIAL RATIOS ANALYSIS", ratios_disp, commentary)
        time.sleep(1)

        # --- Step 4: Dividends & Buybacks ---
        self.console.print("\nStep 4: Dividends & Buybacks - Analyzing Dividends and Buybacks")
        div_disp, div_md = self.get_dividend_and_buyback_info(ticker)
        self.stream_data(div_disp, "Dividends & Buybacks")
        full_context += f"--- Dividends & Buybacks ---\n{div_md}\n\n"
        commentary_prompt = f"Analyze this dividend and buyback data for {ticker_symbol}:\n{div_md}\n\nWhat does it suggest about the company's capital return policy?"
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Dividends")
        full_context += f"--- Analyst Commentary on Dividends ---\n{commentary}\n\n"
        
        # Log Dividends & Buybacks
        self.log_analysis_step("STEP 4: DIVIDENDS & BUYBACKS ANALYSIS", div_disp, commentary)
        time.sleep(1)

        # --- Step 5: Peer Benchmarking ---
        self.console.print("\nStep 5: Peer Benchmarking - Benchmarking Against Peers")
        peer_disp, peer_md = self.get_peer_benchmarking(ticker_symbol)
        self.stream_data(peer_disp, "Peer Benchmarking")
        full_context += f"--- Peer Benchmarking ---\n{peer_md}\n\n"
        commentary_prompt = f"Compare {ticker_symbol} to its peers based on this data:\n{peer_md}\n\nIs it trading at a premium or discount?"
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Peer Comparison")
        full_context += f"--- Analyst Commentary on Peer Comparison ---\n{commentary}\n\n"
        
        # Log Peer Benchmarking
        self.log_analysis_step("STEP 5: PEER BENCHMARKING ANALYSIS", peer_disp, commentary)
        time.sleep(1)

        # --- Step 6: Analyst Consensus ---
        self.console.print("\nStep 6: Analyst Consensus - Fetching Analyst Consensus")
        consensus_disp, consensus_md = self.get_analyst_consensus(ticker)
        self.stream_data(consensus_disp, "Analyst Consensus")
        full_context += f"--- Analyst Consensus ---\n{consensus_md}\n\n"
        commentary_prompt = f"What does the analyst consensus suggest about the future of {ticker_symbol}?\n{consensus_md}"
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Consensus")
        full_context += f"--- Analyst Commentary on Consensus ---\n{commentary}\n\n"
        
        # Log Analyst Consensus
        self.log_analysis_step("STEP 6: ANALYST CONSENSUS ANALYSIS", consensus_disp, commentary)
        time.sleep(1)

        # --- Step 7: Intrinsic Valuation ---
        self.console.print("\nStep 7: Intrinsic Valuation - Performing Intrinsic Valuation")
        dcf_disp, dcf_md = self.perform_dcf_valuation(ticker)
        self.stream_data(dcf_disp, "DCF & PEG Valuation")
        full_context += f"--- DCF & PEG Valuation ---\n{dcf_md}\n\n"
        commentary_prompt = f"Analyze this DCF and PEG valuation for {ticker_symbol}:\n{dcf_md}\n\nWhat is the estimated intrinsic value?"
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Valuation")
        full_context += f"--- Analyst Commentary on Valuation ---\n{commentary}\n\n"
        
        # Log Intrinsic Valuation
        self.log_analysis_step("STEP 7: INTRINSIC VALUATION ANALYSIS", dcf_disp, commentary)
        time.sleep(1)

        

        # --- Step 9: Risk Analysis ---
        self.console.print("\nStep 9: Risk Analysis - Assessing Risks")
        risk_disp, risk_md = self.get_risk_analysis(ticker)
        self.stream_data(risk_disp, "Risk Analysis")
        full_context += f"--- Risk Analysis ---\n{risk_md}\n\n"
        commentary_prompt = f"Summarize the key risks for {ticker_symbol} based on this analysis:\n{risk_md}"
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Risks")
        full_context += f"--- Analyst Commentary on Risks ---\n{commentary}\n\n"
        
        # Log Risk Analysis
        self.log_analysis_step("STEP 9: RISK ANALYSIS", risk_disp, commentary)
        time.sleep(1)

        # --- Step 10: ESG & Governance ---
        self.console.print("\nStep 10: ESG & Governance - Analyzing ESG & Governance")
        esg_disp, esg_md = self.get_esg_controversies(ticker)
        self.stream_data(esg_disp, "ESG & Governance")
        full_context += f"--- ESG & Governance ---\n{esg_md}\n\n"
        commentary_prompt = f"What are the key ESG and governance considerations for {ticker_symbol}?\n{esg_md}"
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on ESG")
        full_context += f"--- Analyst Commentary on ESG ---\n{commentary}\n\n"
        
        # Log ESG & Governance
        self.log_analysis_step("STEP 10: ESG & GOVERNANCE ANALYSIS", esg_disp, commentary)
        time.sleep(1)

        # --- Step 11: Insider & Institutional Trading ---
        self.console.print("\nStep 11: Trading Activity - Analyzing Trading Activity")
        trading_disp, trading_md = self.get_insider_and_institutional_trading(ticker)
        self.stream_data(trading_disp, "Insider & Institutional Trading")
        full_context += f"--- Insider & Institutional Trading ---\n{trading_md}\n\n"
        commentary_prompt = f"What do the recent trading trends suggest about confidence in {ticker_symbol}?\n{trading_md}"
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Trading")
        full_context += f"--- Analyst Commentary on Trading ---\n{commentary}\n\n"
        
        # Log Trading Activity
        self.log_analysis_step("STEP 11: TRADING ACTIVITY ANALYSIS", trading_disp, commentary)
        time.sleep(1)

        # --- Step 12: Liquidity & Events ---
        self.console.print("\nStep 12: Liquidity & Events - Checking Liquidity and Events")
        liq_disp, liq_md = self.get_liquidity_and_event_calendar(ticker)
        self.stream_data(liq_disp, "Liquidity & Event Calendar")
        full_context += f"--- Liquidity & Event Calendar ---\n{liq_md}\n\n"
        commentary_prompt = f"Are there any liquidity concerns or upcoming catalysts for {ticker_symbol}?\n{liq_md}"
        commentary = self.get_live_commentary(commentary_prompt, "Analyst's Thoughts on Liquidity")
        full_context += f"--- Analyst Commentary on Liquidity ---\n{commentary}\n\n"
        
        # Log Liquidity & Events
        self.log_analysis_step("STEP 12: LIQUIDITY & EVENTS ANALYSIS", liq_disp, commentary)
        time.sleep(1)

        # --- Add Disclaimer ---
        disclaimer = '''
        **Data Sources & Disclaimer:**
        This report is for informational purposes only and does not constitute investment advice. The data is sourced from yfinance and may have inaccuracies or delays. The AI-generated commentary is based on this data and should not be solely relied upon for making investment decisions. Always conduct your own thorough research and consult with a qualified financial advisor before investing.
        '''
        full_context += disclaimer

        # --- Final Step: Generate Comprehensive Report ---
        self.generate_final_report(full_context, ticker_symbol)

if __name__ == "__main__":
    tool = DeepResearchTool()
    if len(sys.argv) > 1:
        tool.run(ticker_symbol=sys.argv[1])
    else:
        tool.run()