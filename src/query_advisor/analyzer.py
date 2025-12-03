"""Gemini-powered query analysis for BigQuery performance issues."""

import json
from dataclasses import dataclass
from typing import Optional

import google.generativeai as genai
from google.api_core import exceptions as gcp_exceptions

from .scanner import QueryInfo


@dataclass
class QueryAnalysis:
    """Analysis results for a slow query."""
    query_info: QueryInfo
    summary: str
    bottlenecks: list[str]
    root_causes: list[str]
    complexity_score: int  # 1-10
    estimated_optimization_potential: str  # low, medium, high
    
    def to_dict(self) -> dict:
        """Convert analysis to dictionary."""
        return {
            "job_id": self.query_info.job_id,
            "summary": self.summary,
            "bottlenecks": self.bottlenecks,
            "root_causes": self.root_causes,
            "complexity_score": self.complexity_score,
            "estimated_optimization_potential": self.estimated_optimization_potential
        }


class QueryAnalyzer:
    """Analyzes slow BigQuery queries using Gemini."""
    
    def __init__(self, model_name: str = "gemini-1.5-flash"):
        self.model_name = model_name
        self.model = genai.GenerativeModel(model_name)
    
    def analyze(self, query_info: QueryInfo) -> QueryAnalysis:
        """Analyze a slow query and identify bottlenecks."""
        prompt = self._build_analysis_prompt(query_info)
        
        try:
            response = self.model.generate_content(prompt)
            analysis_text = response.text
        except gcp_exceptions.ResourceExhausted as e:
            # Handle quota exhaustion gracefully
            return QueryAnalysis(
                query_info=query_info,
                summary="Analysis unavailable due to API quota limits. Please try again later.",
                bottlenecks=["Unable to analyze - API quota exceeded"],
                root_causes=["API quota exceeded"],
                complexity_score=5,
                estimated_optimization_potential="unknown"
            )
        except Exception as e:
            # Handle other API errors
            return QueryAnalysis(
                query_info=query_info,
                summary=f"Analysis failed: {str(e)}",
                bottlenecks=["Unable to analyze - API error"],
                root_causes=[str(e)],
                complexity_score=5,
                estimated_optimization_potential="unknown"
            )
        
        return self._parse_analysis_response(query_info, analysis_text)
    
    def _build_analysis_prompt(self, query_info: QueryInfo) -> str:
        """Build the analysis prompt for Gemini."""
        # Truncate very long queries to avoid token limits
        query_text = query_info.query_text
        if len(query_text) > 10000:
            query_text = query_text[:10000] + "\n... [TRUNCATED]"
        
        return f"""Analyze this slow BigQuery query and identify performance bottlenecks.

Query Information:
- Job ID: {query_info.job_id}
- Duration: {query_info.duration_formatted}
- Bytes Processed: {query_info.bytes_processed_formatted}
- Slot Time: {query_info.total_slot_ms}ms
- Cache Hit: {query_info.cache_hit}
{f"- Error: {query_info.error_result}" if query_info.error_result else ""}

SQL Query:
```sql
{query_text}
```

Provide your analysis in the following JSON format:
{{
    "summary": "Brief 1-2 sentence summary of the main performance issue",
    "bottlenecks": ["List of specific bottlenecks identified"],
    "root_causes": ["List of root causes for the slow performance"],
    "complexity_score": <1-10 integer>,
    "estimated_optimization_potential": "low|medium|high"
}}

Respond ONLY with valid JSON, no additional text or markdown formatting.
"""
    
    def _parse_analysis_response(
        self,
        query_info: QueryInfo,
        response_text: str
    ) -> QueryAnalysis:
        """Parse the Gemini response into a QueryAnalysis object."""
        # Clean up response text - remove markdown code blocks if present
        cleaned_text = response_text.strip()
        if cleaned_text.startswith("```"):
            lines = cleaned_text.split("\n")
            # Remove first and last lines (code block markers)
            lines = lines[1:-1] if lines[-1].strip() == "```" else lines[1:]
            cleaned_text = "\n".join(lines)
        
        try:
            data = json.loads(cleaned_text)
        except json.JSONDecodeError as e:
            # Return a fallback analysis if JSON parsing fails
            return QueryAnalysis(
                query_info=query_info,
                summary=f"Analysis parsing failed. Raw response available.",
                bottlenecks=["Unable to parse analysis response"],
                root_causes=[f"JSON parsing error: {str(e)}"],
                complexity_score=5,
                estimated_optimization_potential="unknown"
            )
        
        # Safely extract fields with defaults
        summary = data.get("summary", "No summary available")
        if not isinstance(summary, str):
            summary = str(summary)
        
        bottlenecks = data.get("bottlenecks", [])
        if not isinstance(bottlenecks, list):
            bottlenecks = [str(bottlenecks)]
        bottlenecks = [str(b) for b in bottlenecks]
        
        root_causes = data.get("root_causes", [])
        if not isinstance(root_causes, list):
            root_causes = [str(root_causes)]
        root_causes = [str(r) for r in root_causes]
        
        complexity_score = data.get("complexity_score", 5)
        try:
            complexity_score = int(complexity_score)
            complexity_score = max(1, min(10, complexity_score))
        except (ValueError, TypeError):
            complexity_score = 5
        
        optimization_potential = data.get("estimated_optimization_potential", "medium")
        if optimization_potential not in ["low", "medium", "high", "unknown"]:
            optimization_potential = "medium"
        
        return QueryAnalysis(
            query_info=query_info,
            summary=summary,
            bottlenecks=bottlenecks,
            root_causes=root_causes,
            complexity_score=complexity_score,
            estimated_optimization_potential=optimization_potential
        )
    
    def explain_bottleneck(self, bottleneck: str, query_text: str) -> str:
        """Get a detailed explanation of a specific bottleneck."""
        # Truncate query if too long
        if len(query_text) > 5000:
            query_text = query_text[:5000] + "\n... [TRUNCATED]"
        
        prompt = f"""Explain this BigQuery performance bottleneck in detail:

Bottleneck: {bottleneck}

Query context:
```sql
{query_text}
```

Provide a clear, technical explanation of why this bottleneck occurs and its impact on query performance.
Keep the explanation concise but informative (2-3 paragraphs).
"""
        
        try:
            response = self.model.generate_content(prompt)
            return response.text.strip()
        except Exception as e:
            return f"Unable to generate explanation: {str(e)}"
