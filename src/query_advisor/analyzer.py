"""Query analyzer using Gemini for intelligent analysis."""

import json
from dataclasses import dataclass
from typing import Optional

import google.generativeai as genai

from .recommender import Recommender, Recommendation, format_recommendations


@dataclass
class QueryAnalysis:
    """Results of analyzing a slow query."""
    query_id: str
    query_text: str
    execution_time_ms: float
    bytes_processed: int
    bottleneck_summary: str
    detailed_explanation: str
    recommendations: list[Recommendation]
    raw_execution_details: dict

    def to_dict(self) -> dict:
        """Convert analysis to dictionary."""
        return {
            "query_id": self.query_id,
            "query_text": self.query_text,
            "execution_time_ms": self.execution_time_ms,
            "bytes_processed": self.bytes_processed,
            "bottleneck_summary": self.bottleneck_summary,
            "detailed_explanation": self.detailed_explanation,
            "recommendations": [r.to_dict() for r in self.recommendations],
        }


class QueryAnalyzer:
    """Analyzes BigQuery queries using Gemini for intelligent insights."""

    def __init__(self, gemini_api_key: str, model_name: str = "gemini-1.5-flash"):
        """Initialize the analyzer with Gemini API credentials.
        
        Args:
            gemini_api_key: API key for Gemini.
            model_name: Gemini model to use for analysis.
        """
        genai.configure(api_key=gemini_api_key)
        self.model = genai.GenerativeModel(model_name)
        self.recommender = Recommender()

    def analyze_query(
        self,
        query_id: str,
        query_text: str,
        execution_details: dict,
    ) -> QueryAnalysis:
        """Analyze a slow query and provide optimization insights.
        
        Args:
            query_id: Unique identifier for the query.
            query_text: The SQL query text.
            execution_details: Execution statistics from BigQuery.
            
        Returns:
            QueryAnalysis with bottleneck explanation and recommendations.
        """
        # Extract key metrics
        execution_time_ms = execution_details.get("total_elapsed_time_ms", 0)
        bytes_processed = execution_details.get("total_bytes_processed", 0)
        
        # Get AI-powered analysis
        bottleneck_summary, detailed_explanation = self._get_gemini_analysis(
            query_text, execution_details
        )
        
        # Extract table references from query
        table_refs = self._extract_table_refs(query_text)
        
        # Generate rule-based recommendations
        recommendations = self.recommender.generate_recommendations(
            query_text, table_refs, execution_details
        )
        
        return QueryAnalysis(
            query_id=query_id,
            query_text=query_text,
            execution_time_ms=execution_time_ms,
            bytes_processed=bytes_processed,
            bottleneck_summary=bottleneck_summary,
            detailed_explanation=detailed_explanation,
            recommendations=recommendations,
            raw_execution_details=execution_details,
        )

    def _get_gemini_analysis(
        self,
        query_text: str,
        execution_details: dict,
    ) -> tuple[str, str]:
        """Use Gemini to analyze query and explain bottlenecks.
        
        Returns:
            Tuple of (bottleneck_summary, detailed_explanation).
        """
        prompt = f"""Analyze this BigQuery query and its execution statistics to identify performance bottlenecks.

Query:
```sql
{query_text}
```

Execution Statistics:
{json.dumps(execution_details, indent=2, default=str)}

Provide your analysis in the following JSON format:
{{
    "bottleneck_summary": "A one-sentence summary of the main performance issue",
    "detailed_explanation": "A detailed explanation of why the query is slow, what operations are expensive, and the root causes of performance issues"
}}

Focus on:
1. Data scan volume and efficiency
2. Join operations and their costs
3. Aggregation and grouping overhead
4. Potential data skew issues
5. Subquery and CTE efficiency

Respond with only the JSON, no additional text."""

        try:
            response = self.model.generate_content(prompt)
            result = json.loads(response.text)
            return (
                result.get("bottleneck_summary", "Unable to determine bottleneck"),
                result.get("detailed_explanation", "Analysis not available"),
            )
        except (json.JSONDecodeError, KeyError) as e:
            return (
                "Error parsing Gemini response",
                f"Failed to analyze query: {str(e)}",
            )
        except Exception as e:
            return (
                "Analysis unavailable",
                f"Error during analysis: {str(e)}",
            )

    def _extract_table_refs(self, query_text: str) -> list[str]:
        """Extract table references from query text.
        
        This is a simple extraction - in production you'd use a SQL parser.
        """
        import re
        
        # Match patterns like `project.dataset.table` or dataset.table
        pattern = r'(?:FROM|JOIN)\s+`?([\w-]+(?:\.[\w-]+){1,2})`?'
        matches = re.findall(pattern, query_text, re.IGNORECASE)
        
        return list(set(matches))

    def format_analysis_report(self, analysis: QueryAnalysis) -> str:
        """Format analysis as a readable report."""
        lines = [
            "# Query Analysis Report",
            "",
            f"**Query ID:** {analysis.query_id}",
            f"**Execution Time:** {analysis.execution_time_ms:,.0f} ms",
            f"**Data Processed:** {analysis.bytes_processed / 1024**3:.2f} GB",
            "",
            "## Query",
            "```sql",
            analysis.query_text[:500] + ("..." if len(analysis.query_text) > 500 else ""),
            "```",
            "",
            "## Bottleneck Summary",
            analysis.bottleneck_summary,
            "",
            "## Detailed Analysis",
            analysis.detailed_explanation,
            "",
            format_recommendations(analysis.recommendations),
        ]
        
        return "\n".join(lines)

    async def analyze_query_async(
        self,
        query_id: str,
        query_text: str,
        execution_details: dict,
    ) -> QueryAnalysis:
        """Async version of analyze_query for use with ADK agents."""
        # For now, wrap sync method - can be made truly async later
        return self.analyze_query(query_id, query_text, execution_details)
