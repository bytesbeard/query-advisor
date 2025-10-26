"""ADK agent for interactive query optimization chat."""

from typing import Optional

import google.generativeai as genai

from query_advisor.analyzer import QueryAnalyzer
from query_advisor.scanner import SlowQueryScanner


class QueryAdvisorAgent:
    """Interactive ADK agent for BigQuery optimization conversations."""

    SYSTEM_PROMPT = """
    You are Query Advisor, an expert BigQuery performance consultant. You help data engineers
    optimize their BigQuery queries and understand performance bottlenecks.

    Your capabilities:
    1. Analyze SQL queries for performance issues
    2. Explain BigQuery execution concepts (slots, stages, shuffle, etc.)
    3. Recommend partitioning and clustering strategies
    4. Suggest query rewrites for better performance
    5. Help interpret INFORMATION_SCHEMA data
    6. Advise on BigQuery best practices and cost optimization

    When analyzing queries:
    - Look for SELECT * patterns
    - Check for missing partition filters
    - Identify expensive JOINs and suggest alternatives
    - Recommend approximate aggregation functions where appropriate
    - Consider materialized views for repeated patterns

    Be concise but thorough. Use examples when helpful. If you need more information
    about a query or table, ask the user.
    """

    def __init__(self, project_id: str, model_name: str = "gemini-1.5-flash"):
        """Initialize the chat agent.
        
        Args:
            project_id: Google Cloud project ID for BigQuery access.
            model_name: Gemini model to use.
        """
        self.project_id = project_id
        self.analyzer = QueryAnalyzer(project_id, model_name)
        self.scanner = SlowQueryScanner(project_id)
        
        self.model = genai.GenerativeModel(
            model_name,
            system_instruction=self.SYSTEM_PROMPT,
        )
        self.chat = self.model.start_chat(history=[])
        self._context: Optional[str] = None

    def chat(self, user_message: str) -> str:
        """Process a user message and return the agent's response.
        
        Args:
            user_message: The user's input message.
            
        Returns:
            The agent's response string.
        """
        # Check if user is asking to analyze a specific job
        if self._is_job_id_request(user_message):
            job_id = self._extract_job_id(user_message)
            if job_id:
                return self._analyze_job(job_id, user_message)

        # Check if user wants to see slow queries
        if self._is_scan_request(user_message):
            return self._handle_scan_request(user_message)

        # Regular chat interaction
        response = self.chat.send_message(user_message)
        return response.text

    def _is_job_id_request(self, message: str) -> bool:
        """Check if message contains a job ID analysis request."""
        keywords = ["job", "analyze", "job_id", "job-id"]
        return any(kw in message.lower() for kw in keywords) and ":" in message

    def _extract_job_id(self, message: str) -> Optional[str]:
        """Extract job ID from user message."""
        # Look for patterns like project:location.job_id
        import re
        pattern = r'[a-zA-Z0-9-]+:[a-zA-Z0-9-]+\.[a-zA-Z0-9_-]+'
        match = re.search(pattern, message)
        return match.group(0) if match else None

    def _is_scan_request(self, message: str) -> bool:
        """Check if user wants to scan for slow queries."""
        keywords = ["scan", "slow queries", "find slow", "list queries", "show slow"]
        return any(kw in message.lower() for kw in keywords)

    def _analyze_job(self, job_id: str, original_message: str) -> str:
        """Analyze a specific job and incorporate into chat context."""
        query_info = self.analyzer.get_query_details(job_id)
        
        if not query_info:
            return f"I couldn't find job {job_id}. Please verify the job ID and ensure it's in the format 'project:location.job_id'."

        # Store context for follow-up questions
        self._context = f"Currently analyzing job: {job_id}\nQuery: {query_info['query_text'][:500]}"

        analysis = self.analyzer.analyze(query_info)
        
        response_parts = [
            f"**Analysis for job {job_id}**\n",
            f"**Duration:** {query_info['duration_seconds']:.1f}s | "
            f"**Data Processed:** {self.analyzer._format_bytes(query_info['bytes_processed'])}\n",
            f"\n**Bottleneck Analysis:**\n{analysis['bottleneck_explanation']}\n",
            f"\n**Recommendations:**\n{analysis['recommendations']}",
        ]

        if analysis.get("rewritten_query"):
            response_parts.append(f"\n\n**Suggested Rewrite:**\n```sql\n{analysis['rewritten_query']}\n```")

        return "\n".join(response_parts)

    def _handle_scan_request(self, message: str) -> str:
        """Handle request to scan for slow queries."""
        # Extract threshold if mentioned
        import re
        threshold = 60
        match = re.search(r'(\d+)\s*(s|sec|second)', message.lower())
        if match:
            threshold = int(match.group(1))

        queries = self.scanner.scan(threshold_seconds=threshold, limit=5)
        
        if not queries:
            return f"No queries found exceeding {threshold}s in the last 7 days."

        response_parts = [f"**Top {len(queries)} Slow Queries (>{threshold}s):**\n"]
        
        for i, q in enumerate(queries, 1):
            response_parts.append(
                f"{i}. **{q['job_id'][:30]}...**\n"
                f"   Duration: {q['duration_seconds']:.1f}s | "
                f"Bytes: {self.analyzer._format_bytes(q['bytes_processed'])}\n"
            )

        response_parts.append("\nWould you like me to analyze any of these queries in detail?")
        return "\n".join(response_parts)

    def reset(self):
        """Reset conversation history."""
        self.chat = self.model.start_chat(history=[])
        self._context = None
