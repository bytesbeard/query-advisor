# Query Advisor

A BigQuery performance analyzer that uses Gemini to diagnose slow queries and recommend optimizations. Helps data engineers identify and fix long-running queries through AI-powered analysis of execution plans, slot usage, and query patterns.

## Installation

```bash
pip install -e .
```

Or install dependencies directly:

```bash
pip install -r requirements.txt
```

## Configuration

Set the following environment variables:

```bash
export GOOGLE_CLOUD_PROJECT="your-project-id"
export GOOGLE_APPLICATION_CREDENTIALS="/path/to/service-account.json"
```

## Usage

### Scan for slow queries

```bash
# Scan for queries exceeding 60 seconds (default)
python -m query_advisor scan

# Custom threshold (5 minutes)
python -m query_advisor scan --threshold 300

# Limit results
python -m query_advisor scan --threshold 120 --limit 10
```

### Analyze a specific query

```bash
python -m query_advisor analyze --job-id "your-bigquery-job-id"
```

### Interactive chat interface

```bash
python -m query_advisor chat
```

In chat mode, you can ask questions like:
- "Why is my query slow?"
- "How can I optimize this JOIN?"
- "Should I partition this table?"

## Features

- **Automatic Slow Query Detection**: Scans INFORMATION_SCHEMA for queries exceeding configurable duration thresholds
- **AI-Powered Analysis**: Uses Gemini to analyze execution details and explain bottlenecks in natural language
- **Optimization Recommendations**: Suggests partitioning, clustering, and query rewriting improvements
- **Interactive Chat**: ADK agent interface for follow-up questions about specific queries

## License

MIT
