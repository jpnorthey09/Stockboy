import json
import time
import re
import sys
import os

def typing_effect(text, delay=0.1):
    """Display text with a typing effect animation (word by word)."""
    words = text.split(' ')
    for i, word in enumerate(words):
        sys.stdout.write(word)
        if i < len(words) - 1:  # Don't add space after last word
            sys.stdout.write(' ')
        sys.stdout.flush()
        time.sleep(delay)
    print()  # New line after typing effect

def get_valid_name():
    """Get a valid name from user input with validation."""
    while True:
        name = input().strip()
        # Clear the input line
        sys.stdout.write('\033[1A\033[K')
        sys.stdout.flush()
        
        # Check if name is valid: single word, no unusual symbols/numbers, max 16 chars
        if not name:
            typing_effect("STOCKBOY: Please enter a name.")
            continue
        
        if len(name) > 16:
            typing_effect("STOCKBOY: That name is too long! Please keep it under 16 characters.")
            continue
        
        if not re.match(r'^[A-Za-z]+$', name):
            typing_effect("STOCKBOY: Please use only letters, no numbers or symbols, and keep it as one word.")
            continue
        
        return name

def get_menu_choice(max_option):
    """Get a valid menu choice from user input."""
    while True:
        try:
            user_input = input().strip()
            # Clear the input line
            sys.stdout.write('\033[1A\033[K')
            sys.stdout.flush()
            
            choice = int(user_input)
            if 1 <= choice <= max_option:
                return choice
            else:
                typing_effect(f"STOCKBOY: Please enter a number between 1 and {max_option}.")
        except ValueError:
            typing_effect(f"STOCKBOY: Please enter a valid number between 1 and {max_option}.")

def load_config():
    """Load the current config.json file."""
    try:
        with open('config.json', 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        typing_effect("STOCKBOY: Config file not found. Creating a new one...")
        return {}

def save_config(config):
    """Save the updated config to config.json."""
    with open('config.json', 'w') as f:
        json.dump(config, f, indent=2)

def run_setup():
    """Run the first-time setup questionnaire."""
    print("\n" + "="*50)
    time.sleep(0.5)
    
    # Welcome and get name
    typing_effect("STOCKBOY: Hello stranger. What is your name?")
    name = get_valid_name()
    
    time.sleep(0.5)
    typing_effect(f"STOCKBOY: It's nice to meet you {name}! I am STOCKBOY, Your AI Investing Assistant! I'm going to ask you a few simple questions to help get you set up.")
    time.sleep(1)
    
    # Trading style question
    typing_effect("\nSTOCKBOY: First, How would you describe your trading style?")
    time.sleep(0.5)
    typing_effect("\n1. Long-term investing")
    typing_effect("2. Day trading")
    typing_effect("3. Swing trading")
    typing_effect("4. Dividend investing")
    typing_effect("5. Growth investing")
    typing_effect("6. Value investing")
    typing_effect("7. Index / ETF investing")
    typing_effect("8. I'm not sure yet")
    
    style_choice = get_menu_choice(8)
    style_options = [
        "Long-term investing", "Day trading", "Swing trading", "Dividend investing",
        "Growth investing", "Value investing", "Index / ETF investing", "I'm not sure yet"
    ]
    trading_style = style_options[style_choice - 1]
    
    time.sleep(0.5)
    if style_choice <= 7:
        typing_effect(f"STOCKBOY: Ah {name}! I should have guessed you'd be into {trading_style}!")
    else:
        typing_effect(f"STOCKBOY: Don't worry {name}! We'll figure that out along the way.")
    
    time.sleep(1)
    
    # Industry preference question
    typing_effect("\nSTOCKBOY: Are there any sectors you're most interested in?")
    time.sleep(0.5)
    typing_effect("\n1. Technology")
    typing_effect("2. Mining & Resources")
    typing_effect("3. Healthcare & Biotech")
    typing_effect("4. Financials & Banking")
    typing_effect("5. Renewable Energy")
    typing_effect("6. Consumer Goods & Retail")
    typing_effect("7. Real Estate & Infrastructure")
    typing_effect("8. No preference")
    
    industry_choice = get_menu_choice(8)
    industry_options = [
        "Technology", "Mining & Resources", "Healthcare & Biotech", "Financials & Banking",
        "Renewable Energy", "Consumer Goods & Retail", "Real Estate & Infrastructure", "No preference"
    ]
    industry = industry_options[industry_choice - 1]
    
    time.sleep(0.5)
    if industry_choice <= 7:
        typing_effect(f"STOCKBOY: ...Seriously? {industry}? That's my favorite industry too!")
    else:
        typing_effect("STOCKBOY: Open to everything? I love it!")
    
    time.sleep(1)
    
    # Risk tolerance question
    typing_effect("\nSTOCKBOY: What's your risk tolerance?")
    time.sleep(0.5)
    typing_effect("\n1. Low – I prefer stable, predictable returns")
    typing_effect("2. Medium – I'm okay with some ups and downs")
    typing_effect("3. High – I'm chasing big growth and can handle volatility")
    
    risk_choice = get_menu_choice(3)
    risk_options = ["Low", "Medium", "High"]
    risk_tolerance = risk_options[risk_choice - 1]
    
    time.sleep(0.5)
    if risk_choice == 1:
        typing_effect("STOCKBOY: Wise choice. Slow and steady is the way to go!")
    elif risk_choice == 2:
        typing_effect("STOCKBOY: The perfect balance!")
    else:
        typing_effect("STOCKBOY: No pain, no gain! I knew you were a risk taker!")
    
    time.sleep(1)
    
    # Experience level question
    typing_effect("\nSTOCKBOY: And finally, how experienced are you with trading?")
    time.sleep(0.5)
    typing_effect("\n1. Beginner – Just getting started")
    typing_effect("2. Intermediate – I've placed a few trades")
    typing_effect("3. Advanced – I understand charts, fundamentals, and market cycles")
    
    experience_choice = get_menu_choice(3)
    experience_options = ["Beginner", "Intermediate", "Advanced"]
    experience = experience_options[experience_choice - 1]
    
    time.sleep(1)
    typing_effect(f"\nSTOCKBOY: Fantastic! Thank you {name}! Let's begin.")
    
    # Save user settings to config
    config = load_config()
    config['user_settings'] = {
        'name': name,
        'trading_style': trading_style,
        'preferred_industry': industry,
        'risk_tolerance': risk_tolerance,
        'experience_level': experience
    }
    save_config(config)
    
    time.sleep(1)
    print("\n" + "="*50)
    typing_effect("STOCKBOY: Setup complete! Your preferences have been saved.")

def main():
    """Main function to check if setup is needed and run it if necessary."""
    # Check if config.json exists and has user_settings
    if os.path.exists('config.json'):
        config = load_config()
        if 'user_settings' in config and config['user_settings']:
            print("STOCKBOY: Welcome back! Setup has already been completed.")
            return
    
    # Run first-time setup
    run_setup()

if __name__ == "__main__":
    main()
