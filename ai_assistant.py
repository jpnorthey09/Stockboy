#!/usr/bin/env python3
"""
OpenAI Terminal Chatbot with Persistent Memory and Stock Tools
A terminal-based chatbot that uses OpenAI's latest API features including tool calling,
with persistent conversation memory and yfinance integration for stock prices.
"""

import json
import os
from datetime import datetime
from typing import List, Dict, Any, Optional
import yfinance as yf
import pandas as pd
from openai import OpenAI
from dotenv import load_dotenv
from rich.console import Console
from rich.prompt import Prompt
from newsapi import NewsApiClient
import pyttsx3
import re
import sys

# Load environment variables (prefer api_keys.env if present)
if os.path.exists("api_keys.env"):
    load_dotenv("api_keys.env", override=True)
else:
    load_dotenv()

class StockChatBot:
    def __init__(self):
        # Load configuration
        self.config = self.load_config()
        
        # Initialize console with color settings
        self.console = Console(
            force_terminal=True,
            color_system="auto" if self.config["display_settings"]["text_color"] != "white" else None
        )
        
        # Initialize OpenAI client
        self.client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))
        
        # Initialize news client if API key is available
        news_api_key = os.getenv('NEWS_API_KEY')
        if news_api_key:
            self.news_client = NewsApiClient(api_key=news_api_key)
        else:
            self.news_client = None
            
        # Set conversation file from config
        self.conversation_file = self.config["system_settings"]["conversation_file"]
        self.conversation_history = self.load_conversation_history()
        
        # TTS is now created fresh for each speech operation
        self.tts_engine = None
        
        # Tool definitions using latest OpenAI API format
        self.tools = [
            {
                "type": "function",
                "function": {
                    "name": "get_stock_price",
                    "description": "Get current stock price and basic information for a given stock symbol",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "symbol": {
                                "type": "string",
                                "description": "Stock symbol (e.g., AAPL, GOOGL, TSLA)"
                            }
                        },
                        "required": ["symbol"],
                        "additionalProperties": False
                    },
                    "strict": True
                }
            },
            {
                "type": "function", 
                "function": {
                    "name": "get_stock_history",
                    "description": "Get historical stock data for a given symbol over a specified period",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "symbol": {
                                "type": "string",
                                "description": "Stock symbol (e.g., AAPL, GOOGL, TSLA)"
                            },
                            "period": {
                                "type": "string",
                                "description": "Time period for historical data",
                                "enum": ["1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "ytd", "max"]
                            }
                        },
                        "required": ["symbol", "period"],
                        "additionalProperties": False
                    },
                    "strict": True
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "get_company_info",
                    "description": "Get detailed company information for a given stock symbol",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "symbol": {
                                "type": "string",
                                "description": "Stock symbol (e.g., AAPL, GOOGL, TSLA)"
                            }
                        },
                        "required": ["symbol"],
                        "additionalProperties": False
                    },
                    "strict": True
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "get_company_news",
                    "description": "Get recent news articles about a specific company or stock symbol",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "company": {
                                "type": "string",
                                "description": "Company name or stock symbol (e.g., Apple, AAPL, Tesla, TSLA)"
                            },
                            "days": {
                                "type": "integer",
                                "description": "Number of days back to search for news (1-30, default 7)",
                                "minimum": 1,
                                "maximum": 30
                            }
                        },
                        "required": ["company", "days"],
                        "additionalProperties": False
                    },
                    "strict": True
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "get_user_portfolio",
                    "description": "Get the user's current portfolio information including all stocks, quantities, purchase prices, and total value",
                    "parameters": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False
                    },
                    "strict": True
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "get_financial_reports",
                    "description": "Get recent financial reports including income statement, balance sheet, and cash flow statement for a given stock symbol",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "symbol": {
                                "type": "string",
                                "description": "Stock symbol (e.g., AAPL, GOOGL, TSLA)"
                            },
                            "report_type": {
                                "type": "string",
                                "description": "Type of financial report to retrieve",
                                "enum": ["income_statement", "balance_sheet", "cash_flow", "all"]
                            },
                            "quarterly": {
                                "type": "boolean",
                                "description": "Get quarterly data instead of annual (default: false for annual)"
                            }
                        },
                        "required": ["symbol", "report_type", "quarterly"],
                        "additionalProperties": False
                    },
                    "strict": True
                }
            }
        ]
        
        # Tool function mapping
        self.tool_functions = {
            "get_stock_price": self.get_stock_price,
            "get_stock_history": self.get_stock_history,
            "get_company_info": self.get_company_info,
            "get_company_news": self.get_company_news,
            "get_user_portfolio": self.get_user_portfolio,
            "get_financial_reports": self.get_financial_reports
        }

    def load_config(self) -> Dict[str, Any]:
        """Load configuration from config.json file"""
        config_file = 'config.json'
        default_config = {
            "user_settings": {
                "name": "USER",
                "preferred_greeting": "SYSTEM READY"
            },
            "display_settings": {
                "text_color": "white",
                "status_color": "white", 
                "error_color": "white",
                "terminal_width": 80,
                "show_timestamps": False
            },
            "tts_settings": {
                "enabled": False,
                "voice_rate": 150,
                "voice_volume": 0.8,
                "robotic_voice": True
            },
            "ai_settings": {
                "model": "gpt-4o-mini",
                "temperature": 0.7,
                "max_context_messages": 20
            },
            "news_settings": {
                "default_days": 7,
                "max_articles": 5
            },
            "system_settings": {
                "auto_save_config": True,
                "conversation_file": "conversation_history.json"
            }
        }
        
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r') as f:
                    config = json.load(f)
                    # Merge with defaults in case new settings were added
                    for section, settings in default_config.items():
                        if section not in config:
                            config[section] = settings
                        else:
                            for key, value in settings.items():
                                if key not in config[section]:
                                    config[section][key] = value
                    return config
            else:
                # Create default config file
                with open(config_file, 'w') as f:
                    json.dump(default_config, f, indent=2)
                return default_config
        except Exception as e:
            self.console.print(f"ERROR LOADING CONFIG, USING DEFAULTS: {e}")
            return default_config

    def save_config(self):
        """Save current configuration to file"""
        if self.config["system_settings"]["auto_save_config"]:
            try:
                with open('config.json', 'w') as f:
                    json.dump(self.config, f, indent=2)
            except Exception as e:
                self.console.print(f"ERROR SAVING CONFIG: {e}")

    def test_tts_availability(self):
        """Test if TTS is available on this system"""
        try:
            test_engine = pyttsx3.init()
            if test_engine:
                test_engine.stop()
                return True
        except Exception:
            pass
        return False



    def clean_response_text(self, text: str) -> str:
        """Remove decorative characters from AI response"""
        if not text:
            return text
        
        # Remove asterisks and hash symbols used for markdown formatting
        cleaned_text = text.replace('*', '').replace('#', '')
        return cleaned_text

    def speak_text(self, text: str):
        """Convert text to speech if TTS is enabled"""
        if not self.config["tts_settings"]["enabled"] or not text:
            return
            
        # Create a fresh TTS engine for each speech operation
        # This prevents the engine from getting stuck in a bad state
        temp_engine = None
        try:
            temp_engine = pyttsx3.init()
            
            if not temp_engine:
                self.console.print("TTS: FAILED TO CREATE ENGINE")
                return
                
            # Configure the temporary engine with current settings
            voices = temp_engine.getProperty('voices')
            if self.config["tts_settings"]["robotic_voice"] and voices:
                for voice in voices:
                    if 'microsoft' in voice.name.lower() or 'david' in voice.name.lower():
                        temp_engine.setProperty('voice', voice.id)
                        break
                else:
                    temp_engine.setProperty('voice', voices[0].id)
            
            temp_engine.setProperty('rate', self.config["tts_settings"]["voice_rate"])
            temp_engine.setProperty('volume', self.config["tts_settings"]["voice_volume"])
            
            # Speak the text
            temp_engine.say(text)
            temp_engine.runAndWait()
            
        except Exception as e:
            self.console.print(f"TTS ERROR: {e}")
            
        finally:
            # Clean up the temporary engine
            if temp_engine:
                try:
                    temp_engine.stop()
                except:
                    pass
                temp_engine = None

    def toggle_tts(self):
        """Toggle TTS on/off"""
        self.config["tts_settings"]["enabled"] = not self.config["tts_settings"]["enabled"]
        if self.config["tts_settings"]["enabled"]:
            self.console.print("TTS ENABLED")
            self.speak_text("Text to speech enabled")
        else:
            self.console.print("TTS DISABLED")
        self.save_config()

    def load_conversation_history(self) -> List[Dict[str, Any]]:
        """Load conversation history from JSON file"""
        if os.path.exists(self.conversation_file):
            try:
                with open(self.conversation_file, 'r') as f:
                    return json.load(f)
            except (json.JSONDecodeError, FileNotFoundError):
                return []
        return []

    def save_conversation_history(self):
        """Save conversation history to JSON file"""
        try:
            with open(self.conversation_file, 'w') as f:
                json.dump(self.conversation_history, f, indent=2, default=str)
        except Exception as e:
            self.console.print(f"ERROR SAVING CONVERSATION: {e}")

    def add_to_history(self, role: str, content: str, tool_calls: Optional[List] = None, tool_call_id: Optional[str] = None):
        """Add a message to conversation history"""
        message = {
            "role": role,
            "content": content,
            "timestamp": datetime.now().isoformat()
        }
        
        if tool_calls:
            message["tool_calls"] = tool_calls
        if tool_call_id:
            message["tool_call_id"] = tool_call_id
            
        self.conversation_history.append(message)
        self.save_conversation_history()

    def get_stock_price(self, symbol: str) -> str:
        """Get current stock price using yfinance"""
        try:
            ticker = yf.Ticker(symbol.upper())
            info = ticker.info
            hist = ticker.history(period="1d")
            
            if hist.empty or not info:
                return f"Could not find stock data for symbol: {symbol}"
            
            current_price = hist['Close'].iloc[-1]
            previous_close = info.get('previousClose', current_price)
            change = current_price - previous_close
            change_percent = (change / previous_close) * 100 if previous_close else 0
            
            result = {
                "symbol": symbol.upper(),
                "current_price": round(current_price, 2),
                "previous_close": round(previous_close, 2),
                "change": round(change, 2),
                "change_percent": round(change_percent, 2),
                "volume": info.get('volume', 'N/A'),
                "market_cap": info.get('marketCap', 'N/A')
            }
            
            return json.dumps(result, indent=2)
            
        except Exception as e:
            return f"Error fetching stock data for {symbol}: {str(e)}"

    def get_stock_history(self, symbol: str, period: str) -> str:
        """Get historical stock data"""
        try:
            ticker = yf.Ticker(symbol.upper())
            hist = ticker.history(period=period)
            
            if hist.empty:
                return f"Could not find historical data for symbol: {symbol}"
            
            # Get summary statistics
            latest = hist.iloc[-1]
            oldest = hist.iloc[0]
            highest = hist['High'].max()
            lowest = hist['Low'].min()
            avg_volume = hist['Volume'].mean()
            
            result = {
                "symbol": symbol.upper(),
                "period": period,
                "data_points": len(hist),
                "latest_price": round(latest['Close'], 2),
                "period_start_price": round(oldest['Close'], 2),
                "period_high": round(highest, 2),
                "period_low": round(lowest, 2),
                "average_volume": round(avg_volume, 0),
                "total_return": round(((latest['Close'] - oldest['Close']) / oldest['Close']) * 100, 2)
            }
            
            return json.dumps(result, indent=2)
            
        except Exception as e:
            return f"Error fetching historical data for {symbol}: {str(e)}"

    def get_company_info(self, symbol: str) -> str:
        """Get detailed company information"""
        try:
            ticker = yf.Ticker(symbol.upper())
            info = ticker.info
            
            if not info:
                return f"Could not find company information for symbol: {symbol}"
            
            result = {
                "symbol": symbol.upper(),
                "company_name": info.get('longName', 'N/A'),
                "sector": info.get('sector', 'N/A'),
                "industry": info.get('industry', 'N/A'),
                "country": info.get('country', 'N/A'),
                "website": info.get('website', 'N/A'),
                "business_summary": info.get('longBusinessSummary', 'N/A')[:500] + "..." if info.get('longBusinessSummary') else 'N/A',
                "employees": info.get('fullTimeEmployees', 'N/A'),
                "market_cap": info.get('marketCap', 'N/A'),
                "pe_ratio": info.get('trailingPE', 'N/A'),
                "dividend_yield": info.get('dividendYield', 'N/A')
            }
            
            return json.dumps(result, indent=2)
            
        except Exception as e:
            return f"Error fetching company information for {symbol}: {str(e)}"

    def get_company_news(self, company: str, days: int) -> str:
        """Get recent news articles about a company"""
        if not self.news_client:
            return "NEWS API NOT CONFIGURED - PLEASE SET NEWS_API_KEY ENVIRONMENT VARIABLE"
            
        try:
            # Calculate date range
            from datetime import datetime, timedelta
            to_date = datetime.now()
            from_date = to_date - timedelta(days=days)
            
            # Format dates for API
            from_param = from_date.strftime('%Y-%m-%d')
            to_param = to_date.strftime('%Y-%m-%d')
            
            # Search for news
            response = self.news_client.get_everything(
                q=company,
                from_param=from_param,
                to=to_param,
                language='en',
                sort_by='publishedAt',
                page_size=10
            )
            
            if not response or response.get('status') != 'ok':
                return f"Could not fetch news for {company}"
            
            articles = response.get('articles', [])
            if not articles:
                return f"No recent news found for {company} in the last {days} days"
            
            # Format results for 70s/80s terminal style
            news_data = {
                "company": company.upper(),
                "search_period_days": days,
                "articles_found": len(articles),
                "news_items": []
            }
            
            max_articles = self.config["news_settings"]["max_articles"]
            for i, article in enumerate(articles[:max_articles], 1):
                pub_date = article.get('publishedAt', '')
                if pub_date:
                    # Convert ISO date to readable format
                    try:
                        dt = datetime.fromisoformat(pub_date.replace('Z', '+00:00'))
                        pub_date = dt.strftime('%Y-%m-%d %H:%M')
                    except:
                        pass
                
                news_item = {
                    "item_number": i,
                    "headline": article.get('title', 'NO TITLE')[:100],
                    "source": article.get('source', {}).get('name', 'UNKNOWN SOURCE'),
                    "published": pub_date,
                    "summary": article.get('description', 'NO SUMMARY')[:200] if article.get('description') else 'NO SUMMARY'
                }
                news_data["news_items"].append(news_item)
            
            return json.dumps(news_data, indent=2)
            
        except Exception as e:
            return f"ERROR FETCHING NEWS FOR {company}: {str(e)}"

    def get_user_portfolio(self) -> str:
        """Get the user's portfolio information from portfolio.json"""
        try:
            if not os.path.exists('portfolio.json'):
                return "NO PORTFOLIO FOUND - RUN portfolio.py TO SET UP YOUR PORTFOLIO"
            
            with open('portfolio.json', 'r') as f:
                portfolio_data = json.load(f)
            
            if not portfolio_data.get('stocks'):
                return "PORTFOLIO IS EMPTY - RUN portfolio.py TO ADD STOCKS"
            
            # Calculate current values using yfinance for each stock
            portfolio_summary = {
                "total_stocks": len(portfolio_data['stocks']),
                "total_invested": portfolio_data.get('total_value', 0.0),
                "current_portfolio_value": 0.0,
                "total_gain_loss": 0.0,
                "stocks": []
            }
            
            for stock in portfolio_data['stocks']:
                ticker = stock['ticker']
                quantity = stock['quantity']
                purchase_price = stock['purchase_price']
                invested_amount = quantity * purchase_price
                
                # Get current price
                try:
                    yf_ticker = yf.Ticker(ticker)
                    hist = yf_ticker.history(period="1d")
                    current_price = hist['Close'].iloc[-1] if not hist.empty else purchase_price
                except:
                    current_price = purchase_price  # Fallback to purchase price if unable to get current
                
                current_value = quantity * current_price
                gain_loss = current_value - invested_amount
                gain_loss_percent = (gain_loss / invested_amount) * 100 if invested_amount > 0 else 0
                
                stock_info = {
                    "ticker": ticker,
                    "company_name": stock['company_name'],
                    "quantity": quantity,
                    "purchase_price": round(purchase_price, 2),
                    "current_price": round(current_price, 2),
                    "invested_amount": round(invested_amount, 2),
                    "current_value": round(current_value, 2),
                    "gain_loss": round(gain_loss, 2),
                    "gain_loss_percent": round(gain_loss_percent, 2)
                }
                
                portfolio_summary["stocks"].append(stock_info)
                portfolio_summary["current_portfolio_value"] += current_value
            
            portfolio_summary["current_portfolio_value"] = round(portfolio_summary["current_portfolio_value"], 2)
            portfolio_summary["total_gain_loss"] = round(portfolio_summary["current_portfolio_value"] - portfolio_summary["total_invested"], 2)
            portfolio_summary["total_gain_loss_percent"] = round((portfolio_summary["total_gain_loss"] / portfolio_summary["total_invested"]) * 100 if portfolio_summary["total_invested"] > 0 else 0, 2)
            
            return json.dumps(portfolio_summary, indent=2)
            
        except Exception as e:
            return f"ERROR READING PORTFOLIO: {str(e)}"

    def get_financial_reports(self, symbol: str, report_type: str, quarterly: bool = False) -> str:
        """Get financial reports for a given stock symbol"""
        try:
            ticker = yf.Ticker(symbol.upper())
            
            # Determine which reports to get
            reports_to_get = []
            if report_type == "all":
                reports_to_get = ["income_statement", "balance_sheet", "cash_flow"]
            else:
                reports_to_get = [report_type]
            
            result = {
                "symbol": symbol.upper(),
                "report_period": "quarterly" if quarterly else "annual",
                "reports": {}
            }
            
            for report in reports_to_get:
                try:
                    if report == "income_statement":
                        data = ticker.quarterly_financials if quarterly else ticker.financials
                        report_name = "Income Statement"
                    elif report == "balance_sheet":
                        data = ticker.quarterly_balance_sheet if quarterly else ticker.balance_sheet
                        report_name = "Balance Sheet"
                    elif report == "cash_flow":
                        data = ticker.quarterly_cashflow if quarterly else ticker.cashflow
                        report_name = "Cash Flow Statement"
                    else:
                        continue
                    
                    if data is not None and not data.empty:
                        # Get the most recent 4 periods
                        recent_data = data.iloc[:, :4] if data.shape[1] >= 4 else data
                        
                        # Format the data for better readability
                        formatted_data = {}
                        for column in recent_data.columns:
                            period_data = {}
                            for index in recent_data.index:
                                value = recent_data.loc[index, column]
                                if pd.notnull(value) and isinstance(value, (int, float)):
                                    # Format large numbers in millions/billions
                                    if abs(value) >= 1_000_000_000:
                                        formatted_value = f"{value/1_000_000_000:.2f}B"
                                    elif abs(value) >= 1_000_000:
                                        formatted_value = f"{value/1_000_000:.2f}M"
                                    else:
                                        formatted_value = f"{value:,.0f}"
                                else:
                                    formatted_value = "N/A"
                                period_data[str(index)] = formatted_value
                            formatted_data[str(column)[:10]] = period_data  # Truncate long date strings
                        
                        result["reports"][report_name] = formatted_data
                    else:
                        result["reports"][report_name] = "No data available"
                        
                except Exception as e:
                    result["reports"][report_name] = f"Error retrieving data: {str(e)}"
            
            return json.dumps(result, indent=2)
            
        except Exception as e:
            return f"Error fetching financial reports for {symbol}: {str(e)}"

    def execute_tool_call(self, tool_call) -> str:
        """Execute a tool call and return the result"""
        function_name = tool_call.function.name
        arguments = json.loads(tool_call.function.arguments)
        
        if function_name in self.tool_functions:
            return self.tool_functions[function_name](**arguments)
        else:
            return f"Unknown function: {function_name}"

    def format_messages_for_api(self) -> List[Dict[str, Any]]:
        """Format conversation history for OpenAI API"""
        messages = []
        
        # Add system message
        user_name = self.config["user_settings"]["name"]
        name_greeting = f"The user's name is {user_name}. Address them by name when appropriate." if user_name != "USER" else ""
        
        # Get experience-based communication style
        experience_level = self.config["user_settings"].get("experience_level", "Intermediate")
        experience_guidance = ""
        
        if experience_level == "Beginner":
            experience_guidance = "Speak to the user as if they are new to the stock market. Avoid financial jargon or explain any complex terms in plain English. Use relatable metaphors where helpful, and guide them step by step. Assume no prior experience and keep explanations simple, welcoming, and encouraging."
        elif experience_level == "Intermediate":
            experience_guidance = "Assume the user has a general understanding of stock trading concepts. You can use basic financial terminology but clarify anything that might be unfamiliar. Offer a balance between guidance and efficiency — they likely know the basics but may still appreciate context or tips."
        elif experience_level == "Advanced":
            experience_guidance = "Speak to the user as a confident and experienced trader. Use financial terminology freely and skip basic explanations unless specifically asked. Prioritize actionable insights, data-driven reasoning, and nuanced analysis. Treat them like a peer who values efficiency and precision."

        messages.append({
            "role": "system",
            "content": f"""You are STOCKBOY, an AI stock market assistant with access to real-time market data and news tools.
            
Your identity: You are STOCKBOY - a specialized AI assistant focused on stock market analysis and trading information.
{name_greeting}

Communication Style: {experience_guidance}

You can help users with:
- Getting current stock prices and basic information
- Analyzing historical stock performance
- Providing detailed company information
- Retrieving recent news about companies and stocks
- Accessing detailed financial reports (income statements, balance sheets, cash flow statements)
- Accessing and analyzing their personal portfolio information
- General conversation and questions

When users ask about stocks or companies, use the available tools to get accurate, up-to-date information. 
Be conversational and helpful, and explain financial data in an accessible way.
Always be proactive in using tools when stock-related or news-related questions are asked.

For news requests, if the user doesn't specify a time period, use a reasonable default:
- Use {self.config["news_settings"]["default_days"]} days for general news requests
- Use 1-3 days for "recent" or "latest" news requests  
- Use 14-30 days for broader news research

Refrain from using emojis and special characters purely for decoration such as * or #.
You may introduce yourself as STOCKBOY when appropriate.
"""
        })
        
        # Add conversation history, converting to API format with proper tool message validation
        max_messages = self.config["ai_settings"]["max_context_messages"]
        recent_history = self.conversation_history[-max_messages:] if max_messages > 0 else self.conversation_history
        
        # Filter and validate messages to ensure proper tool call/response pairing
        validated_messages = []
        i = 0
        
        while i < len(recent_history):
            msg = recent_history[i]
            
            # Handle different message types
            if msg["role"] == "user":
                validated_messages.append({"role": "user", "content": msg["content"]})
                
            elif msg["role"] == "assistant":
                api_msg = {"role": "assistant", "content": msg["content"]}
                if "tool_calls" in msg and msg["tool_calls"]:
                    api_msg["tool_calls"] = msg["tool_calls"]
                validated_messages.append(api_msg)
                
            elif msg["role"] == "tool":
                # Only add tool messages if they have a proper tool_call_id and follow an assistant message with tool_calls
                if "tool_call_id" in msg and validated_messages:
                    # Check if the previous message was an assistant with tool_calls
                    prev_msg = validated_messages[-1]
                    if (prev_msg.get("role") == "assistant" and 
                        "tool_calls" in prev_msg and 
                        prev_msg["tool_calls"]):
                        validated_messages.append({
                            "role": "tool",
                            "content": msg["content"],
                            "tool_call_id": msg["tool_call_id"]
                        })
                    # If not properly paired, skip this tool message
            
            i += 1
        
        messages.extend(validated_messages)
        return messages

    def chat_with_ai(self, user_input: str) -> str:
        """Main chat method that handles tool calling"""
        # Add user message to history
        self.add_to_history("user", user_input)
        
        # Prepare messages for API
        messages = self.format_messages_for_api()
        
        try:
            # Initial API call
            response = self.client.chat.completions.create(
                model=self.config["ai_settings"]["model"],
                messages=messages,
                tools=self.tools,
                tool_choice="auto",  # Let model decide when to use tools
                temperature=self.config["ai_settings"]["temperature"]
            )
            
            response_message = response.choices[0].message
            
            # Handle tool calls if present
            if response_message.tool_calls:
                # Add assistant message with tool calls to history
                self.add_to_history(
                    "assistant", 
                    response_message.content or "",
                    tool_calls=[{
                        "id": tc.id,
                        "type": tc.type,
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments
                        }
                    } for tc in response_message.tool_calls]
                )
                
                # Execute tool calls and collect results
                tool_results = []
                for tool_call in response_message.tool_calls:
                    result = self.execute_tool_call(tool_call)
                    tool_results.append({
                        "tool_call_id": tool_call.id,
                        "role": "tool",
                        "content": result
                    })
                    
                    # Add tool result to history
                    self.add_to_history("tool", result, tool_call_id=tool_call.id)
                
                # Get final response with tool results
                messages = self.format_messages_for_api()
                final_response = self.client.chat.completions.create(
                    model=self.config["ai_settings"]["model"],
                    messages=messages,
                    temperature=self.config["ai_settings"]["temperature"]
                )
                
                final_content = final_response.choices[0].message.content
                self.add_to_history("assistant", final_content)
                return final_content
            
            else:
                # No tool calls, just return the response
                content = response_message.content
                self.add_to_history("assistant", content)
                return content
                
        except Exception as e:
            error_str = str(e)
            # Check for tool message validation errors and auto-clean if needed
            if "tool" in error_str.lower() and "messages" in error_str.lower():
                self.console.print("DETECTED CONVERSATION HISTORY CORRUPTION - ATTEMPTING AUTO-REPAIR")
                if self.clean_corrupted_history():
                    self.console.print("HISTORY CLEANED - PLEASE RETRY YOUR REQUEST")
                    return "CONVERSATION HISTORY REPAIRED - PLEASE RETRY YOUR REQUEST"
                else:
                    self.console.print("AUTO-REPAIR FAILED - USE /CLEAR TO RESET CONVERSATION")
                    return "CONVERSATION HISTORY CORRUPTED - USE /CLEAR COMMAND TO RESET"
            
            error_msg = f"ERROR COMMUNICATING WITH OPENAI: {error_str}"
            self.console.print(error_msg)
            return error_msg

    def display_welcome(self):
        """Display welcome message"""
        user_name = self.config["user_settings"]["name"]
        
        ascii_art = r"""
  ____ _____ ___   ____ _  ______   _____   __
 / ___|_   _/ _ \ / ___| |/ / __ ) / _ \ \ / /
 \___ \ | || | | | |   | ' /|  _ \| | | \ V / 
  ___) || || |_| | |___| . \| |_) | |_| || |  
 |____/ |_| \___/ \____|_|\_\____/ \___/ |_|                                                 
                                                                                
THE VIRTUAL TRADING ASSISTANT - VERSION 1.0                                                            
"""
        # Create STOCKBOY greeting
        if user_name != "USER":
            custom_greeting = f"STOCKBOY: Welcome {user_name}! How can I help you today?"
        else:
            custom_greeting = "STOCKBOY: Welcome! How can I help you today?"
        
        welcome_text = f"""
{ascii_art}
{custom_greeting}"""
        self.console.print(welcome_text)

    def display_help(self):
        """Display help information"""
        help_text = """
SYSTEM COMMANDS:
  /CLEAR - CLEAR CONVERSATION HISTORY
  /CONFIG - SHOW CURRENT CONFIGURATION
  /TTS - TOGGLE TEXT-TO-SPEECH ON/OFF
  /TTSTEST - TEST TEXT-TO-SPEECH ENGINE
  /EXIT  - EXIT TERMINAL
  /QUIT  - EXIT TERMINAL
  /HELP  - SHOW THIS MESSAGE

STOCK QUERY EXAMPLES:
  WHAT IS AAPL TRADING AT
  GIVE ME TESLA 6-MONTH PERFORMANCE
  TELL ME ABOUT AMAZON BUSINESS
  COMPARE APPLE AND MICROSOFT STOCK PRICES
  GET RECENT NEWS ABOUT TESLA
  SHOW ME APPLE NEWS FROM LAST WEEK
  SHOW ME MY PORTFOLIO
  HOW IS MY PORTFOLIO PERFORMING

SYSTEM FEATURES:
  PERSISTENT CONVERSATION MEMORY
  REAL-TIME STOCK DATA VIA YFINANCE
  COMPANY INFORMATION AND ANALYSIS
  PERSONAL PORTFOLIO TRACKING AND ANALYSIS
  NATURAL LANGUAGE INTERACTION
        """
        
        self.console.print(help_text)

    def display_config(self):
        """Display current configuration"""
        config_text = f"""
CURRENT SYSTEM CONFIGURATION:

USER SETTINGS:
  NAME: {self.config["user_settings"]["name"]}
  GREETING: {self.config["user_settings"]["preferred_greeting"]}

DISPLAY SETTINGS:
  TEXT COLOR: {self.config["display_settings"]["text_color"]}
  TERMINAL WIDTH: {self.config["display_settings"]["terminal_width"]}
  SHOW TIMESTAMPS: {self.config["display_settings"]["show_timestamps"]}

TTS SETTINGS:
  ENABLED: {self.config["tts_settings"]["enabled"]}
  VOICE RATE: {self.config["tts_settings"]["voice_rate"]}
  VOICE VOLUME: {self.config["tts_settings"]["voice_volume"]}
  ROBOTIC VOICE: {self.config["tts_settings"]["robotic_voice"]}

AI SETTINGS:
  MODEL: {self.config["ai_settings"]["model"]}
  TEMPERATURE: {self.config["ai_settings"]["temperature"]}
  MAX CONTEXT MESSAGES: {self.config["ai_settings"]["max_context_messages"]}

NEWS SETTINGS:
  DEFAULT DAYS: {self.config["news_settings"]["default_days"]}
  MAX ARTICLES: {self.config["news_settings"]["max_articles"]}

SYSTEM SETTINGS:
  AUTO SAVE CONFIG: {self.config["system_settings"]["auto_save_config"]}
  CONVERSATION FILE: {self.config["system_settings"]["conversation_file"]}

TO MODIFY THESE SETTINGS, EDIT THE config.json FILE
        """
        
        self.console.print(config_text)

    def clear_history(self):
        """Clear conversation history"""
        self.conversation_history = []
        self.save_conversation_history()
        self.console.print("CONVERSATION HISTORY CLEARED")
        if self.config["tts_settings"]["enabled"]:
            self.speak_text("Conversation history cleared")

    def clean_corrupted_history(self):
        """Clean up any corrupted tool messages in conversation history"""
        cleaned_history = []
        i = 0
        
        while i < len(self.conversation_history):
            msg = self.conversation_history[i]
            
            if msg["role"] == "tool":
                # Check if this tool message has a corresponding assistant message with tool_calls before it
                has_valid_tool_call = False
                for j in range(len(cleaned_history) - 1, -1, -1):
                    prev_msg = cleaned_history[j]
                    if prev_msg["role"] == "assistant" and "tool_calls" in prev_msg:
                        # Check if any tool call matches this tool message
                        for tool_call in prev_msg["tool_calls"]:
                            if tool_call["id"] == msg.get("tool_call_id"):
                                has_valid_tool_call = True
                                break
                        break
                    elif prev_msg["role"] == "user":
                        break
                
                if has_valid_tool_call:
                    cleaned_history.append(msg)
                # If not valid, skip this tool message (it's orphaned)
            else:
                cleaned_history.append(msg)
            
            i += 1
        
        if len(cleaned_history) != len(self.conversation_history):
            self.conversation_history = cleaned_history
            self.save_conversation_history()
            self.console.print("CLEANED CORRUPTED CONVERSATION HISTORY")
            return True
        return False

    def run(self):
        """Main run loop"""
        self.display_welcome()
        
        # Clean any corrupted conversation history on startup
        self.clean_corrupted_history()
        
        # Check for required API keys
        if not os.getenv('OPENAI_API_KEY'):
            self.console.print("ERROR: OPENAI_API_KEY ENVIRONMENT VARIABLE NOT SET")
            self.console.print("PLEASE SET YOUR OPENAI API KEY IN A .ENV FILE OR ENVIRONMENT VARIABLE")
            return
            
        if not os.getenv('NEWS_API_KEY'):
            self.console.print("WARNING: NEWS_API_KEY ENVIRONMENT VARIABLE NOT SET")
            self.console.print("NEWS FUNCTIONALITY WILL BE UNAVAILABLE")
            self.console.print("GET YOUR FREE API KEY AT: https://newsapi.org/register")
            self.console.print("")
        
        try:
            while True:
                # Get user input
                user_name = self.config["user_settings"]["name"].upper()
                prompt_text = f"\n{user_name}" if user_name != "USER" else "\nUSER"
                user_input = input(f"{prompt_text}: ").strip()
                
                # Display the complete user message in bold
                if user_input:
                    # Clear the input line and replace with bold version
                    sys.stdout.write('\033[1A\033[K')
                    sys.stdout.flush()
                    display_name = user_name if user_name != "USER" else "USER"
                    self.console.print(f"[bold]{display_name}: {user_input}[/bold]")
                
                # Handle commands
                if user_input.lower() in ['/exit', '/quit']:
                    self.console.print("SYSTEM SHUTDOWN")
                    break
                elif user_input.lower() == '/clear':
                    self.clear_history()
                    continue
                elif user_input.lower() == '/help':
                    self.display_help()
                    continue
                elif user_input.lower() == '/config':
                    self.display_config()
                    continue
                elif user_input.lower() == '/tts':
                    self.toggle_tts()
                    continue
                elif user_input.lower() == '/ttstest':
                    if self.config["tts_settings"]["enabled"]:
                        self.console.print("TESTING TTS ENGINE...")
                        if self.test_tts_availability():
                            self.speak_text("This is a test of the text to speech system. I am STOCKBOY.")
                            self.console.print("TTS TEST COMPLETED")
                        else:
                            self.console.print("TTS NOT AVAILABLE ON THIS SYSTEM")
                    else:
                        self.console.print("TTS IS DISABLED - USE /TTS TO ENABLE")
                    continue
                elif not user_input:
                    continue
                
                # Show typing indicator
                with self.console.status("STOCKBOY IS THINKING..."):
                    response = self.chat_with_ai(user_input)
                
                # Display AI response
                cleaned_response = self.clean_response_text(response)
                self.console.print(f"\nSTOCKBOY: {cleaned_response}")
                
                # Speak response if TTS is enabled
                self.speak_text(cleaned_response)
                
        except KeyboardInterrupt:
            self.console.print("\n\nSTOCKBOY: Goodbye!")
        except Exception as e:
            self.console.print(f"SYSTEM ERROR: {e}")

def main():
    """Main entry point"""
    bot = StockChatBot()
    bot.run()

if __name__ == "__main__":
    main()
