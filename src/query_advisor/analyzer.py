"""Gemini-powered query analyzer for BigQuery performance."""

from dataclasses import dataclass
from typing import Optional

import google.generativeai as genai
from google.api_core import exceptions as gcp_exceptions

from .scanner import QueryInfo


@dataclass
class QueryAnalysis:
    """Analysis results for a BigQuery query."""
    job_id: str
    summary: str
    bottlenecks: list[str]
    recommendations: list[str]
    estimated_improvement: Optional[str] = None
    rewritten_query: Optional[str] = None


class AnalyzerError(Exception):
    """Custom exception for analyzer errors."""
    pass


class QueryAnalyzer:
    """Analyzes BigQuery queries using Gemini."""
    
    DEFAULT_MODEL = "gemini-1.5-flash"
    
    def __init__(self, model_name: Optional[str] = None, api_key: Optional[str] = None):
        """Initialize the analyzer.
        
        Args:
            model_name: Gemini model to use (default: gemini-1.5-flash)
            api_key: Optional API key (uses default credentials if not provided)
        """
        self.model_name = model_name or self.DEFAULT_MODEL
        
        if api_key:
            genai.configure(api_key=api_key)
        
        try:
            self.model = genai.GenerativeModel(self.model_name)
        except Exception as e:
            raise AnalyzerError(f"Failed to initialize Gemini model: {e}")
    
    def _format_bytes(self, bytes_value: int) -> str:
        """Format bytes into human-readable string."""
        if bytes_value == 0:
            return "0 B"
        for unit in ['B', 'KB', 'MB', 'GB', 'TB', 'PB']:
            if abs(bytes_value) < 1024.0:
                return f"{bytes_value:.2f} {unit}"
            bytes_value /= 1024.0
        return f"{bytes_value:.2f} PB"
    
    def _format_duration(self, seconds: float) -> str:
        """Format duration into human-readable string."""
        if seconds < 60:
            return f"{seconds:.1f} seconds"
        elif seconds < 3600:
            minutes = seconds / 60
            return f"{minutes:.1f} minutes"
        else:
            hours = seconds / 3600
            return f"{hours:.1f} hours"
    
    def _build_analysis_prompt(self, query_info: QueryInfo) -> str:
        """Build the prompt for query analysis."""
        # Handle missing or zero values gracefully
        bytes_processed = self._format_bytes(query_info.total_bytes_processed)
        bytes_billed = self._format_bytes(query_info.total_bytes_billed)
        duration = self._format_duration(query_info.duration_seconds)
        slot_seconds = query_info.total_slot_ms / 1000 if query_info.total_slot_ms else 0
        
        tables_str = ", ".join(query_info.referenced_tables) if query_info.referenced_tables else "No tables referenced"
        
        prompt = f"""Analyze this BigQuery query for performance issues and provide optimization recommendations.

QUERY:
```sql
{query_info.query if query_info.query else 'Query text not available'}
```

EXECUTION STATISTICS:
- Duration: {duration}
- Bytes Processed: {bytes_processed}
- Bytes Billed: {bytes_billed}
- Slot Time: {slot_seconds:.1f} seconds
- Cache Hit: {query_info.cache_hit}
- Referenced Tables: {tables_str}
"""
        
        if query_info.error_message:
            prompt += f"- Error: {query_info.error_message}\n"
        
        prompt += """
Please provide:
1. A brief summary of what this query does and its performance characteristics
2. Identified bottlenecks (list each one)
3. Specific optimization recommendations (list each one)
4. Estimated improvement potential (e.g., "Could reduce bytes scanned by 80%")
5. If applicable, a rewritten version of the query with optimizations applied

Format your response as follows:
SUMMARY: <summary>
BOTTLENECKS:
- <bottleneck 1>
- <bottleneck 2>
RECOMMENDATIONS:
- <recommendation 1>
- <recommendation 2>
ESTIMATED IMPROVEMENT: <improvement>
REWRITTEN QUERY:
```sql
<rewritten query or "N/A" if no changes needed>
```
"""
        return prompt
    
    def analyze(self, query_info: QueryInfo) -> QueryAnalysis:
        """Analyze a query and provide recommendations.
        
        Args:
            query_info: Query information from the scanner
            
        Returns:
            QueryAnalysis with bottlenecks and recommendations
        """
        if not query_info.query:
            return QueryAnalysis(
                job_id=query_info.job_id,
                summary="Query text not available for analysis",
                bottlenecks=["Cannot analyze without query text"],
                recommendations=["Ensure query text is captured in INFORMATION_SCHEMA"],
            )
        
        prompt = self._build_analysis_prompt(query_info)
        
        try:
            response = self.model.generate_content(prompt)
            response_text = response.text
        except gcp_exceptions.ResourceExhausted as e:
            raise AnalyzerError(f"API quota exceeded: {e}")
        except gcp_exceptions.InvalidArgument as e:
            raise AnalyzerError(f"Invalid request to Gemini API: {e}")
        except Exception as e:
            raise AnalyzerError(f"Failed to generate analysis: {e}")
        
        return self._parse_response(query_info.job_id, response_text)
    
    def _parse_response(self, job_id: str, response_text: str) -> QueryAnalysis:
        """Parse the Gemini response into structured analysis."""
        summary = ""
        bottlenecks = []
        recommendations = []
        estimated_improvement = None
        rewritten_query = None
        
        lines = response_text.split("\n")
        current_section = None
        query_lines = []
        in_query_block = False
        
        for line in lines:
            line_stripped = line.strip()
            
            if line_stripped.startswith("SUMMARY:"):
                summary = line_stripped[8:].strip()
                current_section = "summary"
            elif line_stripped == "BOTTLENECKS:":
                current_section = "bottlenecks"
            elif line_stripped == "RECOMMENDATIONS:":
                current_section = "recommendations"
            elif line_stripped.startswith("ESTIMATED IMPROVEMENT:"):
                estimated_improvement = line_stripped[21:].strip()
                current_section = "improvement"
            elif line_stripped == "REWRITTEN QUERY:":
                current_section = "rewritten"
            elif line_stripped.startswith("```sql"):
                in_query_block = True
            elif line_stripped == "```" and in_query_block:
                in_query_block = False
                if query_lines:
                    rewritten_query = "\n".join(query_lines).strip()
                    if rewritten_query.upper() == "N/A":
                        rewritten_query = None
            elif in_query_block:
                query_lines.append(line)
            elif line_stripped.startswith("- ") and current_section == "bottlenecks":
                bottlenecks.append(line_stripped[2:])
            elif line_stripped.startswith("- ") and current_section == "recommendations":
                recommendations.append(line_stripped[2:])
            elif current_section == "summary" and line_stripped and not summary:
                summary = line_stripped
        
        return QueryAnalysis(
            job_id=job_id,
            summary=summary or "Analysis completed",
            bottlenecks=bottlenecks or ["No specific bottlenecks identified"],
            recommendations=recommendations or ["No specific recommendations"],
            estimated_improvement=estimated_improvement,
            rewritten_query=rewritten_query,
        )
