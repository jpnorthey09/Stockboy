#!/usr/bin/env python3
"""
STOCKBOY - Main Application Launcher
Central hub for all stockboy functionality including portfolio management,
deep research, and AI assistant chat.
"""

import os
import sys
from rich.console import Console
from rich.prompt import Prompt
import time
import pygame

# Import the main classes from each module
from ai_assistant import StockChatBot
from deep_research import DeepResearchTool
from portfolio import run_portfolio_setup, load_portfolio
# Background catalyst pollers (ported orchestrator)
try:
    from stock_search import start_background_pollers
except Exception:
    start_background_pollers = None

class StockboyLauncher:
    def __init__(self):
        self.console = Console(force_terminal=True, color_system="auto")
        self.sound_enabled = self.init_sound_system()
    
    def init_sound_system(self):
        """Initialize pygame sound system"""
        try:
            pygame.mixer.init()
            return True
        except Exception as e:
            self.console.print(f"Warning: Could not initialize sound system: {e}")
            return False
    
    def play_sound(self, sound_file):
        """Play a sound file if sound system is available"""
        if not self.sound_enabled:
            return
        
        try:
            if os.path.exists(sound_file):
                sound = pygame.mixer.Sound(sound_file)
                sound.play()
            else:
                self.console.print(f"Warning: Sound file not found: {sound_file}")
        except Exception as e:
            self.console.print(f"Warning: Could not play sound {sound_file}: {e}")
    
    def play_startup_sound(self):
        """Play the startup sound"""
        self.play_sound("sounds/startup.wav")
    
    def play_command_sound(self):
        """Play the command sound"""
        self.play_sound("sounds/command.wav")
    
    def cleanup_sound_system(self):
        """Clean up pygame sound system"""
        if self.sound_enabled:
            try:
                pygame.mixer.quit()
            except Exception:
                pass
    
    def display_welcome(self):
        """Display the main STOCKBOY welcome screen with logo"""
        # Define the logo lines with gradient colors from pastel blue to pastel pink
        logo_lines = [
            ("", "white"),  # Empty line
            ("░██████╗████████╗░█████╗░░█████╗░██╗░░██╗██████╗░░█████╗░██╗░░░██╗", "rgb(173,216,230)"),  # Light blue
            ("██╔════╝╚══██╔══╝██╔══██╗██╔══██╗██║░██╔╝██╔══██╗██╔══██╗╚██╗░██╔╝", "rgb(176,196,222)"),  # Light steel blue
            ("╚█████╗░░░░██║░░░██║░░██║██║░░╚═╝█████═╝░██████╦╝██║░░██║░╚████╔╝░", "rgb(186,182,213)"),  # Light purple
            ("░╚═══██╗░░░██║░░░██║░░██║██║░░██╗██╔═██╗░██╔══██╗██║░░██║░░╚██╔╝░░", "rgb(203,162,207)"),  # Medium purple
            ("██████╔╝░░░██║░░░╚█████╔╝╚█████╔╝██║░╚██╗██████╦╝╚█████╔╝░░░██║░░░", "rgb(221,160,221)"),  # Plum
            ("╚═════╝░░░░╚═╝░░░░╚════╝░░╚════╝░╚═╝░░╚═╝╚═════╝░░╚════╝░░░░╚═╝░░░", "rgb(255,182,193)"),  # Light pink
            ("", "white"),  # Empty line
            ("THE VIRTUAL TRADING ASSISTANT - VERSION 1.0", "white")  # White
        ]
        
        # Print each line with its specific color
        for line_text, color in logo_lines:
            self.console.print(line_text, style=color)
    
    def display_main_menu(self):
        """Display the main menu options"""
        menu_text = """
MAIN MENU - SELECT AN OPTION:

1. PORTFOLIO MANAGEMENT
2. DEEP RESEARCH
3. AI ASSISTANT CHAT
4. STOCK SEARCH & ANALYSIS
5. VIEW RESEARCH REPORTS
6. EXIT
"""
        self.console.print(menu_text)
    
    def get_menu_choice(self):
        """Get user's menu choice with validation"""
        while True:
            try:
                choice = input("\nENTER YOUR CHOICE (1-6): ").strip()
                
                # Clear the input line and show the choice in bold
                sys.stdout.write('\033[1A\033[K')
                sys.stdout.flush()
                self.console.print(f"[bold]CHOICE: {choice}[/bold]")
                
                choice_num = int(choice)
                if 1 <= choice_num <= 6:
                    self.play_command_sound()
                    return choice_num
                else:
                    self.console.print("STOCKBOY: Please enter a number between 1 and 6.")
            except ValueError:
                self.console.print("STOCKBOY: Please enter a valid number (1-6).")
    
    def show_portfolio_summary(self):
        """Show a quick portfolio summary before entering portfolio management"""
        try:
            portfolio = load_portfolio()
            if portfolio.get("stocks"):
                total_stocks = len(portfolio["stocks"])
                total_value = portfolio.get("total_value", 0)
                self.console.print(f"\nCURRENT PORTFOLIO: {total_stocks} stocks, Total Value: ${total_value:.2f}")
            else:
                self.console.print("\nNO PORTFOLIO FOUND - WILL SET UP A NEW PORTFOLIO")
        except Exception:
            self.console.print("\nNO PORTFOLIO FOUND - WILL SET UP A NEW PORTFOLIO")
    
    def launch_portfolio_management(self):
        """Launch the portfolio management system"""
        self.console.print("\n" + "="*60)
        self.console.print("LAUNCHING PORTFOLIO MANAGEMENT SYSTEM")
        self.console.print("="*60)
        
        self.show_portfolio_summary()
        time.sleep(1)
        
        try:
            run_portfolio_setup()
        except Exception as e:
            self.console.print(f"ERROR LAUNCHING PORTFOLIO MANAGEMENT: {e}")
        
        self.console.print("\nRETURNING TO MAIN MENU...")
        time.sleep(2)
    
    def launch_deep_research(self):
        """Launch the deep research tool"""
        self.console.print("\n" + "="*60)
        self.console.print("LAUNCHING DEEP RESEARCH TOOL")
        self.console.print("="*60)
        time.sleep(1)
        
        try:
            research_tool = DeepResearchTool()
            research_tool.run()
        except Exception as e:
            self.console.print(f"ERROR LAUNCHING DEEP RESEARCH: {e}")
        
        self.console.print("\nRETURNING TO MAIN MENU...")
        time.sleep(2)
    
    def launch_ai_assistant(self):
        """Launch the AI assistant chat"""
        self.console.print("\n" + "="*60)
        self.console.print("LAUNCHING AI ASSISTANT CHAT")
        self.console.print("="*60)
        time.sleep(1)
        
        try:
            chatbot = StockChatBot()
            chatbot.run()
        except Exception as e:
            self.console.print(f"ERROR LAUNCHING AI ASSISTANT: {e}")
        
        self.console.print("\nRETURNING TO MAIN MENU...")
        time.sleep(2)
    
    def launch_stock_search(self):
        """Launch the stock search and analysis tool"""
        self.console.print("\n" + "="*60)
        self.console.print("LAUNCHING STOCK SEARCH & ANALYSIS")
        self.console.print("="*60)
        time.sleep(1)
        
        try:
            # Ask for risk preference
            self.console.print("\nSelect risk level:")
            self.console.print("1. Balanced — steady growth, moderate volatility (default)")
            self.console.print("2. Aggressive — high potential gain, higher volatility/risk")
            risk_choice = input("Enter choice (1-2): ").strip()

            # Import and run the stock search module
            import stock_search
            if risk_choice == "2":
                stock_search.run_aggressive_stock_search()
            else:
                stock_search.main()
            # Ensure explicit pause before returning to main menu
            try:
                input("\nPress ENTER to return to the main menu...")
            except Exception:
                pass
        except Exception as e:
            self.console.print(f"ERROR LAUNCHING STOCK SEARCH: {e}")
        
        self.console.print("\nRETURNING TO MAIN MENU...")
        time.sleep(2)
    
    def check_dependencies(self):
        """Check if required API keys and dependencies are available"""
        warnings = []
        
        # Check for OpenAI API key
        if not os.getenv('OPENAI_API_KEY'):
            warnings.append("WARNING: OPENAI_API_KEY not found - AI features will not work")
        
        # Check for FMP API key
        if not os.getenv('FMP_API_KEY'):
            warnings.append("WARNING: FMP_API_KEY not found - Stock search features will not work")
        
        # Check for News API key
        if not os.getenv('NEWS_API_KEY'):
            warnings.append("WARNING: NEWS_API_KEY not found - News features will be limited")
        
        if warnings:
            self.console.print("\nSYSTEM WARNINGS:")
            for warning in warnings:
                self.console.print(f"  {warning}")
            self.console.print("  Set these keys in a .env file for full functionality\n")
    
    def get_available_reports(self):
        """Get list of available research reports"""
        reports_dir = "reports"
        if not os.path.exists(reports_dir):
            return []
        
        reports = []
        for filename in os.listdir(reports_dir):
            if filename.endswith('.md'):
                reports.append(filename)
        
        # Sort by date (newest first)
        reports.sort(reverse=True)
        return reports
    
    def display_reports_menu(self, reports):
        """Display available reports menu"""
        self.console.print("\nAVAILABLE RESEARCH REPORTS:")
        self.console.print("="*50)
        
        for i, report in enumerate(reports, 1):
            # Extract ticker and date from filename
            parts = report.replace('.md', '').split('_')
            if len(parts) >= 4:
                ticker = parts[0]
                date = parts[-1]
                self.console.print(f"{i}. {ticker} - {date}")
            else:
                self.console.print(f"{i}. {report}")
        
        self.console.print(f"{len(reports) + 1}. RETURN TO MAIN MENU")
    
    def get_report_choice(self, max_reports):
        """Get user's report choice with validation"""
        while True:
            try:
                choice = input(f"\nSELECT REPORT (1-{max_reports + 1}): ").strip()
                
                # Clear the input line and show the choice in bold
                sys.stdout.write('\033[1A\033[K')
                sys.stdout.flush()
                self.console.print(f"[bold]CHOICE: {choice}[/bold]")
                
                choice_num = int(choice)
                if 1 <= choice_num <= max_reports + 1:
                    self.play_command_sound()
                    return choice_num
                else:
                    self.console.print(f"STOCKBOY: Please enter a number between 1 and {max_reports + 1}.")
            except ValueError:
                self.console.print(f"STOCKBOY: Please enter a valid number (1-{max_reports + 1}).")
    
    def stream_report_content(self, filepath):
        """Stream report content word by word"""
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # Extract title from filename for display
            filename = os.path.basename(filepath)
            title_parts = filename.replace('.md', '').split('_')
            if len(title_parts) >= 4:
                ticker = title_parts[0]
                date = title_parts[-1]
                title = f"{ticker} RESEARCH REPORT - {date}"
            else:
                title = filename.replace('.md', '').upper()
            
            self.console.print(f"\n{'='*60}")
            self.console.print(f"DISPLAYING: {title}")
            self.console.print(f"{'='*60}\n")
            
            # Stream content word by word while preserving line breaks
            lines = content.split('\n')
            for line in lines:
                if line.strip():  # Only process non-empty lines
                    words = line.split()
                    for word in words:
                        print(word, end=' ', flush=True)
                        time.sleep(0.03)  # Small delay between words for streaming effect
                    print()  # New line after each line of content
                else:
                    print()  # Print empty line to preserve spacing
            self.console.print(f"\n{'='*60}")
            self.console.print("END OF REPORT")
            self.console.print(f"{'='*60}")
            
            # Wait for user to press enter
            input("\nPRESS ENTER TO CONTINUE...")
            
        except Exception as e:
            self.console.print(f"ERROR READING REPORT: {e}")
    
    def launch_report_viewer(self):
        """Launch the research report viewer"""
        self.console.print("\n" + "="*60)
        self.console.print("RESEARCH REPORT VIEWER")
        self.console.print("="*60)
        
        reports = self.get_available_reports()
        
        if not reports:
            self.console.print("\nNO RESEARCH REPORTS FOUND")
            self.console.print("Run DEEP RESEARCH to generate reports")
            time.sleep(2)
            return
        
        while True:
            self.display_reports_menu(reports)
            choice = self.get_report_choice(len(reports))
            
            if choice == len(reports) + 1:  # Return to main menu
                break
            
            # Display selected report
            selected_report = reports[choice - 1]
            report_path = os.path.join("reports", selected_report)
            self.stream_report_content(report_path)
        
        self.console.print("\nRETURNING TO MAIN MENU...")
        time.sleep(1)
    
    def run(self):
        """Main application loop"""
        try:
            # Clear screen and display welcome
            os.system('clear' if os.name == 'posix' else 'cls')
            self.display_welcome()
            
            # Play startup sound
            self.play_startup_sound()
            time.sleep(0.5)  # Give startup sound time to play
            
            # Check dependencies
            self.check_dependencies()
            # Start background pollers (non-blocking) for catalysts
            try:
                if start_background_pollers:
                    start_background_pollers()
            except Exception:
                pass
            
            # Main menu loop
            while True:
                self.display_main_menu()
                choice = self.get_menu_choice()
                
                if choice == 1:
                    self.launch_portfolio_management()
                elif choice == 2:
                    self.launch_deep_research()
                elif choice == 3:
                    self.launch_ai_assistant()
                elif choice == 4:
                    self.launch_stock_search()
                elif choice == 5:
                    self.launch_report_viewer()
                elif choice == 6:
                    self.console.print("\nSTOCKBOY: Thanks for using STOCKBOY! Goodbye!")
                    break
                
                # Clear screen before showing menu again
                os.system('clear' if os.name == 'posix' else 'cls')
                
        except KeyboardInterrupt:
            self.console.print("\n\nSTOCKBOY: Application interrupted. Goodbye!")
        except Exception as e:
            self.console.print(f"\nFATAL ERROR: {e}")
            self.console.print("Please check your installation and try again.")
        finally:
            # Clean up sound system
            self.cleanup_sound_system()

def main():
    """Main entry point"""
    launcher = StockboyLauncher()
    launcher.run()

if __name__ == "__main__":
    main()