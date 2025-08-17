# Stockboy - AI-Powered Stock Analysis & Portfolio Management

A comprehensive Python-based stock analysis and portfolio management system that combines technical analysis, fundamental data, news sentiment, and AI-powered insights to identify high-potential investment opportunities.

## Features

- **Multi-Source Data Integration**: Yahoo Finance, Alpha Vantage, News API, and FDA data
- **AI-Powered Analysis**: OpenAI integration for narrative analysis and investment insights
- **Technical Analysis**: 67+ engineered features including moving averages, RSI, MACD, Bollinger Bands
- **Fundamental Analysis**: P/E ratios, market cap, revenue growth, debt analysis
- **News Sentiment Analysis**: Real-time news monitoring and sentiment scoring
- **Portfolio Management**: Track positions, calculate returns, and manage watchlists
- **Risk Assessment**: Volatility analysis, correlation matrices, and Kelly Criterion betting
- **Interactive Interface**: Command-line interface with rich output formatting

## Quick Start

### Prerequisites
- Python 3.11+
- Required API keys (see Configuration section)

### Installation
```bash
# Clone the repository
git clone <your-repo-url>
cd stockboy

# Install dependencies
pip install -r requirements.txt

# Set up environment variables
cp api_keys.env.example api_keys.env
# Edit api_keys.env with your API keys
```

### Configuration
Create an `api_keys.env` file with your API keys:
```env
OPENAI_API_KEY=your_openai_key_here
ALPHA_VANTAGE_API_KEY=your_alpha_vantage_key_here
NEWS_API_KEY=your_news_api_key_here
```

### Usage
```bash
# Run the main application
python main.py

# Run aggressive stock search
python stock_search.py --mode aggressive

# Run deep research on specific stocks
python deep_research.py --symbols AAPL,MSFT,GOOGL
```

## Project Structure

```
stockboy/
├── main.py                 # Main application entry point
├── stock_search.py         # Core stock search and analysis engine
├── deep_research.py        # In-depth stock research and analysis
├── ai_assistant.py         # OpenAI integration and AI analysis
├── portfolio.py            # Portfolio management and tracking
├── config.json             # Configuration settings
├── requirements.txt        # Python dependencies
├── .gitignore             # Git ignore patterns
└── README.md              # This file
```

## Key Components

### Stock Search Engine (`stock_search.py`)
- Multi-criteria stock screening
- Technical and fundamental analysis
- Risk-adjusted scoring algorithms
- Real-time data fetching

### AI Assistant (`ai_assistant.py`)
- OpenAI GPT integration
- Investment narrative generation
- Risk assessment and recommendations
- Portfolio optimization suggestions

### Portfolio Management (`portfolio.py`)
- Position tracking and P&L calculation
- Risk metrics and correlation analysis
- Rebalancing recommendations
- Performance attribution

## API Dependencies

- **Yahoo Finance**: Stock price data and fundamental metrics
- **Alpha Vantage**: Technical indicators and market data
- **News API**: Financial news and sentiment analysis
- **OpenAI**: AI-powered analysis and insights

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## License

This project is licensed under the MIT License - see the LICENSE file for details.

## Disclaimer

This software is for educational and research purposes only. It is not intended to provide financial advice. Always conduct your own research and consult with qualified financial professionals before making investment decisions.

## Support

For questions or support, please open an issue on GitHub or contact the development team.
