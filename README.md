# Spread Trades

A comprehensive trading dashboard and calculator for gold-silver ratio spread trades, developed by Hughes & Company LLC.

## Overview

The Spread Trades application provides advanced tools for analyzing and executing precious metals spread trades, with a focus on the gold-silver ratio (GSR). This sophisticated trading platform offers real-time market data, margin calculations, and position sizing recommendations.

## Features

### 🏆 **Gold-Silver Ratio Dashboard**
- Real-time GSR monitoring and analysis
- Interactive contract month selection
- Dynamic account size calculations
- Professional trading interface

### 📊 **Advanced Trade Calculator**
- **Position Strategy Selection**: Choose between BUY_GOLD_SELL_SILVER or BUY_SILVER_SELL_GOLD
- **Ratio Analysis**: Current vs. target ratio calculations
- **Margin Optimization**: Spread margin calculations with 67% offset
- **Risk Management**: Stop-loss and take-profit scenarios
- **Position Sizing**: Optimal contract combinations based on account size

### 💰 **Margin Management**
- Maintenance margin calculations for SIL (Silver) and MGC (Gold) contracts
- Spread margin optimization (67% offset from standalone margins)
- Account size-based position limits
- Real-time margin requirement monitoring

### 📈 **Market Data Integration**
- Live price feeds via Yahoo Finance
- Historical ratio analysis
- Contract month specifications (F, G, H, J, K, M)
- Real-time P&L calculations

## Installation

### Prerequisites
- Python 3.8+
- pip package manager

### Setup Instructions

1. **Clone the repository:**
```bash
git clone https://github.com/klefebvre6/spread_trades.git
cd spread_trades
```

2. **Install dependencies:**
```bash
pip install -r requirements.txt
```

3. **Run the application:**
```bash
python gsr.py
```

4. **Access the dashboard:**
Open your browser and navigate to `http://localhost:8080`

## Project Structure

```
GSR/
├── gsr.py                 # Main application (19KB)
├── reboot_gsr.bat        # Windows service restart script
├── requirements.txt       # Python dependencies
├── README.md             # This documentation
└── .gitignore            # Git ignore rules
```

## Key Components

### **gsr.py** - Main Application
- **Dash Web Framework**: Modern, responsive web interface
- **Yahoo Finance Integration**: Real-time market data
- **Advanced Calculations**: Ratio analysis, margin optimization, P&L scenarios
- **Interactive Controls**: Dynamic dropdowns and input fields
- **Professional UI**: Clean, trading-focused design

### **Trading Logic**
- **Ratio Calculations**: Current GSR vs. target ratios
- **Position Sizing**: Optimal contract combinations
- **Margin Optimization**: Spread margin with 67% offset
- **Risk Management**: Stop-loss and take-profit scenarios
- **Account Management**: Size-based position limits

### **Contract Specifications**
- **Silver (SIL)**: 1000 oz contracts, $3,300 maintenance margin
- **Gold (MGC)**: 10 oz contracts, $1,650 maintenance margin
- **Spread Offset**: 67% margin reduction for spread positions
- **Month Codes**: F, G, H, J, K, M (February through December)

## Usage

### **Dashboard Interface**
1. **Select Contract Months**: Choose gold and silver contract months
2. **Set Account Size**: Enter your trading account size
3. **Choose Strategy**: Select BUY_GOLD_SELL_SILVER or BUY_SILVER_SELL_GOLD
4. **Set Target Ratio**: Define your target gold-silver ratio
5. **Optional Stop-Loss**: Set stop-loss ratio for risk management

### **Output Analysis**
- **Position Details**: Contract quantities and directions
- **Ratio Analysis**: Current vs. target ratios with discrepancy percentages
- **P&L Scenarios**: Take-profit and stop-loss calculations
- **Margin Requirements**: Standalone and spread margin calculations
- **Top Combinations**: Best contract combinations within account limits

### **Margin Calculations**
- **Account Limit**: 50% of account size for margin allocation
- **Spread Optimization**: 67% margin reduction for spread positions
- **Position Limits**: Maximum contract quantities based on margin
- **Risk Warnings**: Alerts for positions exceeding margin limits

## Technical Specifications

### **Dependencies**
- **Dash**: Web framework for interactive dashboards
- **yfinance**: Yahoo Finance data integration
- **logging**: Comprehensive logging system
- **datetime**: Time-based calculations

### **Port Configuration**
- **Default Port**: 8080
- **Development Mode**: Debug enabled for development
- **Host**: Localhost (127.0.0.1)

### **Performance Features**
- **Real-time Updates**: Live market data integration
- **Efficient Calculations**: Optimized ratio and margin algorithms
- **Responsive Design**: Mobile-friendly interface
- **Fast Loading**: Minimal dependencies for quick startup

## Trading Strategies

### **Long Ratio (BUY_GOLD_SELL_SILVER)**
- **Objective**: Profit from GSR expansion
- **Execution**: Buy gold contracts, sell silver contracts
- **Risk**: GSR contraction
- **Use Case**: Expecting gold to outperform silver

### **Short Ratio (BUY_SILVER_SELL_GOLD)**
- **Objective**: Profit from GSR contraction
- **Execution**: Buy silver contracts, sell gold contracts
- **Risk**: GSR expansion
- **Use Case**: Expecting silver to outperform gold

## Risk Management

### **Position Sizing**
- **Account Limits**: Maximum 50% margin allocation
- **Contract Limits**: Calculated based on maintenance margins
- **Spread Optimization**: 67% margin reduction for efficiency

### **Stop-Loss Protection**
- **Ratio-based Stops**: Set stop-loss at specific GSR levels
- **P&L Calculation**: Real-time loss estimation
- **Risk Assessment**: Position size vs. account size analysis

### **Margin Monitoring**
- **Real-time Tracking**: Live margin requirement updates
- **Limit Alerts**: Warnings for positions exceeding limits
- **Optimization Suggestions**: Alternative position recommendations

## Development

### **Code Structure**
- **Modular Design**: Separated concerns for maintainability
- **Clean Architecture**: Clear separation of UI and business logic
- **Error Handling**: Comprehensive logging and user feedback
- **Documentation**: Inline comments and clear variable names

### **Extensibility**
- **Additional Metals**: Easy to add platinum, palladium, etc.
- **New Strategies**: Framework for additional trading strategies
- **Data Sources**: Pluggable data provider architecture
- **UI Components**: Reusable Dash components

## License

This project is proprietary to Hughes & Company LLC. All rights reserved.

## Contact

For questions, support, or collaboration opportunities:
- **Company**: Hughes & Company LLC
- **Email**: dhughes@hughesandco.ltd
- **Website**: www.hughesandco.ltd

## Disclaimer

This software is for educational and informational purposes only. It does not constitute investment advice. Trading futures involves substantial risk of loss and is not suitable for all investors. Past performance is not indicative of future results.
