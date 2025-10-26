"""Query Advisor - BigQuery performance analyzer with Gemini-powered recommendations."""

__version__ = "0.1.0"

from query_advisor.analyzer import QueryAnalyzer
from query_advisor.scanner import SlowQueryScanner

__all__ = ["QueryAnalyzer", "SlowQueryScanner"]
