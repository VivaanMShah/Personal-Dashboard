"""Research tools for your portfolio: earnings and macro dates, SEC filings, daily screens, paper trade ideas,
risk checks, a signal lab and options theses.

    market.py   your tickers, quotes, events, filings, screens and market-wide discovery
    ideas.py    paper trade ideas with a scorecard, and portfolio risk checks
    signals.py  backtested rules you write, and what the options market prices in
    loop.py     the background checks
    api.py      the routes for the Markets tab

Everything reads public data (Yahoo Finance, SEC EDGAR, the Fed's calendar) and writes only to data/.
Nothing places trades or talks to a broker.
"""
