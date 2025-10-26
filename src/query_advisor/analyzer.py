"""Query analyzer using Gemini for optimization recommendations."""

import json
from typing import Dict, Any, Optional

import google.generativeai as genai
from google.cloud import bigquery


class QueryAnalyzer:
    """Analyzes BigQuery queries and provides AI-powered optimization recommendations."""

    ANALYSIS_PROMPT = """
    You are a BigQuery performance expert. Analyze the following query and its execution details,
    then provide optimization recommendations.

    Query:
    ```sql
    {query_text}
    ```

    Execution Details:
    - Duration: {duration_seconds} seconds
    - Bytes Processed: {bytes_processed}
    - Slot Hours: {slot_hours}
    - Cache Hit: {cache_hit}
    - Statement Type: {statement_type}

    Query Stages:
    {stages_info}

    Provide your analysis in the following JSON format:
    {{
        "bottleneck_explanation": "Clear explanation of why this query is slow, written for a data engineer",
        "recommendations": "Numbered list of specific, actionable optimization recommendations including partitioning, clustering, query rewrites, etc.",
        "rewritten_query": "If applicable, provide an optimized version of the query. Otherwise null.",
        "estimated_improvement": "Rough estimate of potential improvement (e.g., '50-70% reduction in duration')"
    }}

    Focus on practical BigQuery optimizations like:
    - Partitioning and clustering strategies
    - Avoiding SELECT *
    - Optimizing JOINs (broadcast vs shuffle)
    - Reducing data scanned with filters
    - Using approximate aggregation functions
    - Materialized views or BI Engine considerations
    """

    def __init__(self, project_id: str, model_name: str = "gemini-1.5-flash"):
        """Initialize analyzer with project and model configuration.
        
        Args:
            project_id: Google Cloud project ID.
            model_name: Gemini model to use for analysis.
        """
        self.project_id = project_id
        self.client = bigquery.Client(project=project_id)
        self.model = genai.GenerativeModel(model_name)

    def get_query_details(self, job_id: str) -> Optional[Dict[str, Any]]:
        """Fetch detailed information about a specific query job.
        
        Args:
            job_id: BigQuery job ID.
            
        Returns:
            Dictionary with query details or None if not found.
        """
        try:
            job = self.client.get_job(job_id)
            
            stages = []
            if job.query_plan:
                stages = [
                    {
                        "name": stage.name,
                        "slot_ms": stage.slot_ms,
                        "records_read": stage.records_read,
                        "records_written": stage.records_written,
                        "wait_ratio_avg": stage.wait_ratio_avg,
                        "compute_ratio_avg": stage.compute_ratio_avg,
                    }
                    for stage in job.query_plan
                ]

            return {
                "job_id": job_id,
                "query_text": job.query,
                "duration_seconds": (job.ended - job.started).total_seconds() if job.ended and job.started else 0,
                "bytes_processed": job.total_bytes_processed or 0,
                "slot_hours": (job.slot_millis or 0) / 1000 / 3600,
                "cache_hit": job.cache_hit,
                "statement_type": job.statement_type,
                "stages": stages,
            }
        except Exception as e:
            print(f"Error fetching job details: {e}")
            return None

    def analyze(self, query_info: Dict[str, Any]) -> Dict[str, Any]:
        """Analyze query and generate optimization recommendations.
        
        Args:
            query_info: Dictionary containing query details from get_query_details.
            
        Returns:
            Dictionary with analysis results including bottleneck explanation and recommendations.
        """
        # Format stages info for the prompt
        stages_info = "No stage information available"
        if query_info.get("stages"):
            stages_info = json.dumps(query_info["stages"], indent=2)

        prompt = self.ANALYSIS_PROMPT.format(
            query_text=query_info["query_text"],
            duration_seconds=query_info["duration_seconds"],
            bytes_processed=self._format_bytes(query_info["bytes_processed"]),
            slot_hours=f"{query_info['slot_hours']:.2f}",
            cache_hit=query_info["cache_hit"],
            statement_type=query_info["statement_type"],
            stages_info=stages_info,
        )

        response = self.model.generate_content(prompt)
        
        # Parse JSON response from Gemini
        try:
            response_text = response.text
            # Extract JSON from markdown code block if present
            if "```json" in response_text:
                response_text = response_text.split("```json")[1].split("```")[0]
            elif "```" in response_text:
                response_text = response_text.split("```")[1].split("```")[0]
            
            return json.loads(response_text.strip())
        except json.JSONDecodeError:
            # Fallback if JSON parsing fails
            return {
                "bottleneck_explanation": response.text,
                "recommendations": "See analysis above.",
                "rewritten_query": None,
                "estimated_improvement": "Unknown",
            }

    def _format_bytes(self, num_bytes: int) -> str:
        """Format bytes into human-readable string."""
        for unit in ["B", "KB", "MB", "GB", "TB"]:
            if abs(num_bytes) < 1024.0:
                return f"{num_bytes:.1f} {unit}"
            num_bytes /= 1024.0
        return f"{num_bytes:.1f} PB"
